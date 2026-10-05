#!/usr/bin/env python3
"""Build patched Android services from pinned local class inputs without editing AOSP."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
AOSP = ROOT.parent / 'AOSP-OP8'
BASE = AOSP / 'out/soong/.intermediates'
PREFIX = 'com/android/server/theming/ThemeInitializationObserver'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'artifacts/android-bootfix')
    args = parser.parse_args()
    out = args.output.resolve()
    if not out.is_relative_to(ROOT / 'artifacts'):
        raise ValueError('Output must stay inside X-Boot artifacts')
    out.mkdir(parents=True, exist_ok=True)
    original = out / 'original-services.jar'
    installed = AOSP / 'out/target/product/instantnoodle/system/framework/services.jar'
    combined = BASE / 'frameworks/base/services/services/android_common/combined/services.jar'
    framework = BASE / 'frameworks/base/framework-minus-apex/android_common/combined/framework.jar'
    source = ROOT / 'android/bootfix/ThemeInitializationObserver.java'
    if sha(original) != sha(installed):
        raise ValueError('Device services and reference build do not match')
    records = {str(p): sha(p) for p in (original, installed, combined, framework, source)}
    classes = out / 'classes'
    classes.mkdir(exist_ok=True)
    jdk = AOSP / 'prebuilts/jdk/jdk21/linux-x86/bin'
    # Existing full class jars keep package-private methods and current API signatures.
    subprocess.run([str(jdk / 'javac'), '-source', '17', '-target', '17',
                    '-proc:none', '-classpath', str(combined) + ':' + str(framework),
                    '-d', str(classes), str(source)], check=True)
    patches = {str(p.relative_to(classes)): p.read_bytes()
               for p in classes.rglob('*.class')}
    if not patches or any(not name.startswith(PREFIX) for name in patches):
        raise ValueError('Unexpected class patch scope')
    staged = out / 'theme-classes.jar'
    with zipfile.ZipFile(staged, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, data in patches.items():
            archive.writestr(name, data)
    dex = out / 'theme-dex.zip'
    libraries = None
    for ninja in sorted((AOSP / 'out/soong').glob('build.aosp_instantnoodle.*.ninja')):
        content = ninja.read_text()
        start = content.find('out/soong/.intermediates/frameworks/base/services/services/android_common/dex/services.jar $')
        if start < 0:
            continue
        end = content.find('\nbuild $', start)
        match = re.search(r'^    r8Flags = (.*)$', content[start:end], re.M)
        if match:
            flags = shlex.split(match[1])
            libraries = [AOSP / flags[i + 1] for i, flag in enumerate(flags) if flag == '--lib']
            break
    if not libraries:
        raise ValueError('Cannot identify original service library inputs')
    records.update({str(p): sha(p) for p in libraries})
    d8 = AOSP / 'out/host/linux-x86/framework/d8.jar'
    command = [str(jdk / 'java'), '-Xmx2g', '-cp', str(d8),
               'com.android.tools.r8.D8', '--release', '--min-api', '35',
               '--output', str(dex), '--classpath', str(combined)]
    for library in libraries:
        command += ['--lib', str(library)]
    subprocess.run(command + [str(staged)], check=True)
    # Recompiling all of services can change unrelated compiler-generated classes.
    # Instead merge only this observer's DEX definitions into the original installed JAR.
    dexlib = out / 'tools/dexlib2-2.5.2.jar'
    if sha(dexlib) != '5a5c8982d8bd7d6e3bb1a0713049e3c78b719ec32b20f6b619885cec30a0dd61':
        raise ValueError('Pinned dexlib2 dependency changed')
    guava = AOSP / 'prebuilts/tools/common/m2/repository/com/google/guava/guava/32.1.1-jre/guava-32.1.1-jre.jar'
    helper = ROOT / 'android/bootfix/MergeThemeDex.java'
    records.update({str(p): sha(p) for p in (dexlib, guava, helper, d8)})
    helper_classes = out / 'merge-tool-classes'
    helper_classes.mkdir(exist_ok=True)
    cp = str(dexlib) + ':' + str(guava)
    subprocess.run([str(jdk / 'javac'), '-cp', cp, '-d', str(helper_classes), str(helper)], check=True)
    merged = out / 'merged-dex'
    result = subprocess.run([str(jdk / 'java'), '-Xmx8g', '-cp', str(helper_classes) + ':' + cp,
                             'MergeThemeDex', str(original), str(dex), str(merged)],
                            capture_output=True, text=True)
    (out / 'dex-merge-verification.log').write_text(result.stdout + result.stderr)
    result.check_returncode()
    print(result.stdout)
    counts = {key: int(value) for key, value in re.findall(r'^(\w+)=(\d+)$', result.stdout, re.M)}
    if counts.get('unrelated_classes_identical', 0) < 18000:
        raise ValueError('Unexpected original service class count')
    unaligned = out / 'services-unaligned.jar'
    with zipfile.ZipFile(original) as before, zipfile.ZipFile(unaligned, 'w', zipfile.ZIP_STORED) as after:
        for entry in before.infolist():
            if not entry.filename.endswith('.dex'):
                after.writestr(entry, before.read(entry.filename))
        for path in sorted(merged.glob('*.dex')):
            after.writestr(path.name, path.read_bytes())
    image = out / 'services.jar'
    zipalign = AOSP / 'out/host/linux-x86/bin/zipalign'
    subprocess.run([str(zipalign), '-f', '4', str(unaligned), str(image)], check=True)
    subprocess.run([str(zipalign), '-c', '4', str(image)], check=True)
    if any(sha(Path(path)) != value for path, value in records.items()):
        raise ValueError('A read-only build input changed')
    result = dict(inputs=records, output=str(image), output_sha256=sha(image),
                  patched_classes=sorted(patches), dex_class_verification=counts,
                  aosp_inputs_unchanged=True, device_operations=False,
                  whole_services_recompiled=False, untouched_dex_classes_canonical_bytes_identical=True,
                  dependency_source='https://repo.maven.apache.org/maven2/org/smali/dexlib2/2.5.2/dexlib2-2.5.2.jar',
                  requires_device_boot_validation=True)
    (out / 'services-manifest.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
