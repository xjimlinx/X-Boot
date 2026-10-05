#!/usr/bin/env python3
"""Compile/run the patched production Java with host-only Android boundary stubs.

This exercises the observer itself, not a Python reimplementation. It is not an
AOSP instrumentation/device test and does not compile shared Android outputs.
"""
from pathlib import Path
import json
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
JAVA = ROOT / 'android/bootfix/ThemeInitializationObserver.java'
STUBS = {
'android/Manifest.java': 'package android; public class Manifest { public static class permission { public static final String SUBSCRIBE_TO_KEYGUARD_LOCKED_STATE="test"; }}',
'android/annotation/RequiresPermission.java': 'package android.annotation; public @interface RequiresPermission { String value(); }',
'android/app/WallpaperColors.java': 'package android.app; public class WallpaperColors {}',
'android/app/WallpaperManager.java': 'package android.app; public class WallpaperManager { public static final int FLAG_SYSTEM=1; }',
'android/content/BroadcastReceiver.java': 'package android.content; public abstract class BroadcastReceiver { public abstract void onReceive(Context c,Intent i); }',
'android/content/Context.java': '''package android.content; public class Context { public BroadcastReceiver receiver; public int removed; public Intent registerReceiver(BroadcastReceiver r,IntentFilter f,String p,android.os.Handler h){receiver=r;return null;} public void unregisterReceiver(BroadcastReceiver r){removed++;} }''',
'android/content/Intent.java': '''package android.content; public class Intent { public static final String ACTION_OVERLAY_CHANGED="overlay",EXTRA_USER_ID="user"; private final String pkg;private final int user; public Intent(String p,int u){pkg=p;user=u;} public android.net.Uri getData(){return new android.net.Uri(pkg);} public int getIntExtra(String k,int d){return user;} }''',
'android/content/IntentFilter.java': 'package android.content; public class IntentFilter { public IntentFilter(String s){} public void addDataScheme(String s){} }',
'android/net/Uri.java': 'package android.net; public class Uri { private String s; public Uri(String v){s=v;}public String getSchemeSpecificPart(){return s;} }',
'android/os/Handler.java': '''package android.os; public class Handler { private final java.util.Queue<Runnable> q=new java.util.concurrent.ConcurrentLinkedQueue<>(); public boolean post(Runnable r){q.add(r);return true;}public void drain(){Runnable r;while((r=q.poll())!=null)r.run();} }''',
'android/os/UserHandle.java': 'package android.os; public class UserHandle { public static final int USER_NULL=-10000; }',
'android/util/Slog.java': 'package android.util; public class Slog { public static void d(String t,String s){} public static void i(String t,String s){} }',
'android/view/Display.java': 'package android.view; public class Display { public static final int DEFAULT_DISPLAY=0; }',
'com/android/internal/os/BackgroundThread.java': 'package com.android.internal.os; public class BackgroundThread { private static final android.os.Handler h=new android.os.Handler();public static android.os.Handler getHandler(){return h;} }',
'com/android/server/LocalServices.java': 'package com.android.server; public class LocalServices {public static com.android.server.wm.WindowManagerInternal wm;public static <T>T getService(Class<T> k){return k.cast(wm);} }',
'com/android/server/SystemService.java': 'package com.android.server; public class SystemService {public static final int PHASE_THIRD_PARTY_APPS_CAN_START=600,PHASE_BOOT_COMPLETED=1000;}',
'com/android/server/wallpaper/WallpaperManagerInternal.java': 'package com.android.server.wallpaper; public class WallpaperManagerInternal {public interface ColorsChangedCallbackInternal {void onColorsChanged(android.app.WallpaperColors c,int w,int d,int u,boolean f);} }',
'com/android/server/wm/WindowManagerInternal.java': 'package com.android.server.wm; public class WindowManagerInternal {public volatile boolean ready=true;public void setThemeReady(boolean r){ready=r;} }',
'com/android/server/theming/ThemeEnvironment.java': 'package com.android.server.theming; class ThemeEnvironment {volatile int user=10;volatile boolean booting=true;int getCurrentUserId(){return user;}boolean isBooting(){return booting;} }',
'com/android/server/theming/ThemeManagerImpl.java': '''package com.android.server.theming; class ThemeManagerImpl { boolean needs=true,update=false;volatile boolean confirmed=false; java.util.concurrent.atomic.AtomicInteger initialized=new java.util.concurrent.atomic.AtomicInteger(); int signaled; boolean requiresWallpaperForInitialization(int u){return needs;}boolean initializeThemingSystem(){initialized.incrementAndGet();return update;}boolean checkAndSignalReady(int u){return confirmed;}void onThemingSystemReady(){signaled++;} }''',
'com/android/server/theming/ThemeWallpaperManager.java': '''package com.android.server.theming; class ThemeWallpaperManager {boolean available=true,registered=false;int removed,queries;android.app.WallpaperColors colors;com.android.server.wallpaper.WallpaperManagerInternal.ColorsChangedCallbackInternal cb;boolean isWallpaperManagerAvailable(){return available;}void addOnColorsChangedListener(com.android.server.wallpaper.WallpaperManagerInternal.ColorsChangedCallbackInternal c,android.os.Handler h){cb=c;registered=true;}void removeOnColorsChangedListener(com.android.server.wallpaper.WallpaperManagerInternal.ColorsChangedCallbackInternal c){removed++;}android.app.WallpaperColors getWallpaperColors(int w,int u){if(!registered)throw new AssertionError("read before listener registration");queries++;return colors;} }''',
'com/android/server/theming/ObserverHarness.java': '''package com.android.server.theming;
import android.app.WallpaperColors;import com.android.internal.os.BackgroundThread;import com.android.server.LocalServices;import com.android.server.wm.WindowManagerInternal;
public class ObserverHarness {
 static int passed;static void check(boolean v){if(!v)throw new AssertionError();}
 static class T {final ThemeManagerImpl impl=new ThemeManagerImpl();final ThemeWallpaperManager wp=new ThemeWallpaperManager();final ThemeEnvironment env=new ThemeEnvironment();final android.content.Context ctx=new android.content.Context();final WindowManagerInternal wm=new WindowManagerInternal();final ThemeInitializationObserver obs=new ThemeInitializationObserver(ctx,impl,wp,env);T(){BackgroundThread.getHandler().drain();LocalServices.wm=wm;obs.onStart();}void register(){obs.registerListeners();}void drain(){BackgroundThread.getHandler().drain();}int count(){return impl.initialized.get();}void event(){wp.cb.onColorsChanged(new WallpaperColors(),1,0,env.user,true);}void phase(){obs.onBootPhase(600);drain();} }
 public static void main(String[] args)throws Exception {
  T t=new T();t.wp.colors=new WallpaperColors();t.register();t.drain();check(t.count()==1&&t.wm.ready&&t.wp.queries==1);passed++;
  t=new T();t.register();t.drain();check(t.count()==0&&!t.wm.ready);t.wp.colors=new WallpaperColors();t.phase();check(t.count()==1&&t.wm.ready);passed++;
  t=new T();t.register();t.drain();check(t.count()==0);t.phase();check(t.count()==1&&t.wm.ready&&t.impl.signaled==1);passed++;
  t=new T();t.wp.colors=new WallpaperColors();t.register();t.drain();t.event();t.phase();t.obs.onBootPhase(1000);check(t.count()==1);passed++;
  t=new T();t.impl.update=true;t.register();t.drain();t.phase();check(t.count()==1&&!t.wm.ready&&t.wp.removed==0);t.ctx.receiver.onReceive(t.ctx,new android.content.Intent("android",11));check(!t.wm.ready);t.impl.confirmed=true;t.ctx.receiver.onReceive(t.ctx,new android.content.Intent("android",10));check(t.wm.ready&&t.wp.removed==1);passed++;
  t=new T();t.register();t.env.user=20;t.drain();check(t.count()==0&&t.wp.queries==0);t.phase();check(t.count()==1);passed++;
  t=new T();t.register();t.drain();final T concurrent=t;java.util.concurrent.CountDownLatch go=new java.util.concurrent.CountDownLatch(1);Thread[] threads=new Thread[12];for(int i=0;i<threads.length;i++){threads[i]=new Thread(()->{try{go.await();concurrent.event();}catch(InterruptedException e){throw new AssertionError(e);}});threads[i].start();}go.countDown();for(Thread q:threads)q.join();check(t.count()==1);passed++;
  t=new T();t.wp.available=false;t.register();check(t.count()==1&&t.wm.ready&&t.wp.queries==0);passed++;
  System.out.println("production-observer-cases="+passed+" PASS");
 }
}
'''
}

with tempfile.TemporaryDirectory(prefix='theme-observer-') as tmp:
    base=Path(tmp)
    files=[]
    for path,source in STUBS.items():
        f=base/path;f.parent.mkdir(parents=True,exist_ok=True);f.write_text(source);files.append(str(f))
    compiled=subprocess.run(['javac','-d',str(base/'classes'),str(JAVA),*files],capture_output=True,text=True)
    if compiled.returncode:raise RuntimeError(compiled.stderr)
    run=subprocess.run(['java','-cp',str(base/'classes'),'com.android.server.theming.ObserverHarness'],capture_output=True,text=True)
    if run.returncode:raise RuntimeError(run.stderr)
    assert run.stdout.strip()=='production-observer-cases=8 PASS'
    print(json.dumps({'production_source':str(JAVA),'cases':8,'result':'PASS','android_boundaries':'host stubs','aosp_instrumentation_run':False,'device_contact':False}))
