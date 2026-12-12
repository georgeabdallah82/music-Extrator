#!/usr/bin/env bash
# Galaxy Glass — Phase 1 device audit.
# STRICTLY READ-ONLY: only getprop / pm list / dumpsys / settings get / cmd ... list|help.
# Installs nothing, changes no setting, never invokes su.
# Usage: plug in the phone with USB debugging on, then:  bash audit.sh  [-s SERIAL]
set -u
ADB=(adb "$@")
OUT="galaxy-audit-$(date +%Y%m%d-%H%M%S).txt"
sh_()  { "${ADB[@]}" shell "$1" 2>/dev/null | tr -d '\r'; }
prop() { sh_ "getprop $1"; }
sec()  { printf '\n===== %s =====\n' "$1"; }
kv()   { printf '%-34s %s\n' "$1" "${2:-<empty>}"; }

command -v adb >/dev/null || { echo "adb not found. Install Android platform-tools first."; exit 1; }
state=$("${ADB[@]}" get-state 2>&1)
[ "$state" = "device" ] || { echo "No authorized device ($state). Enable USB debugging and accept the RSA prompt."; exit 1; }

pkgver() { sh_ "dumpsys package $1" | grep -m1 -o 'versionName=[^ ]*' | cut -d= -f2; }
has()    { sh_ "pm list packages $1" | grep -qx "package:$1" && echo yes || echo no; }

{
sec "DEVICE"
for p in ro.product.model ro.product.device ro.product.name ro.product.manufacturer ro.boot.hardware ro.soc.model ro.hardware.chipname ro.csc.sales_code ro.boot.em.model; do kv "$p" "$(prop $p)"; done

sec "SOFTWARE"
for p in ro.build.version.release ro.build.version.sdk ro.build.version.oneui ro.build.version.sem ro.build.display.id ro.build.PDA ro.build.version.incremental ro.build.version.security_patch ro.build.type ro.build.tags; do kv "$p" "$(prop $p)"; done
kv "kernel" "$(sh_ 'uname -r')"

sec "BOOTLOADER / VERIFIED BOOT / KNOX (read-only)"
for p in ro.boot.flash.locked ro.boot.verifiedbootstate ro.boot.vbmeta.device_state ro.boot.warranty_bit ro.warranty_bit sys.oem_unlock_allowed ro.oem_unlock_supported ro.boot.veritymode ro.config.knox ro.config.tima; do kv "$p" "$(prop $p)"; done
kv "su binary on PATH" "$(sh_ 'command -v su || echo none')"
kv "Magisk/KernelSU/APatch pkgs" "$(sh_ 'pm list packages' | grep -Ei 'magisk|kernelsu|apatch' | tr '\n' ' ')"
kv "SELinux" "$(sh_ getenforce)"

sec "DISPLAY / BLUR"
kv "wm size" "$(sh_ 'wm size' | tr '\n' ' ')"
kv "wm density" "$(sh_ 'wm density' | tr '\n' ' ')"
kv "sf supports_background_blur" "$(prop ro.surface_flinger.supports_background_blur)"
kv "sf.disable_blurs" "$(prop persist.sys.sf.disable_blurs)"
kv "global disable_window_blurs" "$(sh_ 'settings get global disable_window_blurs')"
kv "reduce transparency (secure)" "$(sh_ 'settings get system accessibility_reduce_transparency')"
kv "animator duration scale" "$(sh_ 'settings get global animator_duration_scale')"
kv "peak refresh rate" "$(sh_ 'settings get system peak_refresh_rate')"
kv "GPU" "$(sh_ 'dumpsys SurfaceFlinger' | grep -m1 -E 'GLES:' )"
kv "night mode (ui)" "$(sh_ 'cmd uimode night')"

sec "MEMORY"
sh_ 'cat /proc/meminfo' | head -3

sec "OVERLAY MANAGER (RRO)"
kv "cmd overlay fabricate available" "$(sh_ 'cmd overlay help' | grep -q fabricate && echo yes || echo no)"
echo "--- overlays currently enabled ([x]) for key targets ---"
for t in android com.android.systemui com.sec.android.app.launcher com.android.settings com.samsung.android.honeyboard; do
  echo "# $t"; sh_ "cmd overlay list $t" | head -40
done

sec "SAMSUNG COMPONENT VERSIONS"
for p in com.android.systemui com.sec.android.app.launcher com.android.settings com.samsung.android.lool com.samsung.android.honeyboard com.samsung.android.app.aodservice com.samsung.android.themestore com.samsung.android.themecenter com.samsung.android.app.galaxyfinder com.sec.android.app.sbrowser com.samsung.android.dialer com.samsung.android.calendar com.sec.android.app.popupcalculator com.samsung.android.app.cocktailbarservice; do
  kv "$p" "$(pkgver $p)"
done

sec "CUSTOMIZATION APPS PRESENT"
for p in com.samsung.android.goodlock com.samsung.android.themedesigner com.samsung.android.qstuner com.samsung.android.lockstar com.samsung.android.app.homestar com.samsung.android.pluginrecents com.samsung.android.soundassistant com.samsung.systemui.navillera com.samsung.android.app.clockface com.samsung.android.wonderland.wallpaper.app com.samsung.android.keyscafe moe.shizuku.privileged.api; do
  kv "$p" "$(has $p)"
done

sec "SHIZUKU STATUS"
kv "shizuku server running" "$(sh_ 'ps -A' | grep -q shizuku_server && echo yes || echo no)"

sec "PERMISSION-RELEVANT FLAGS"
kv "hidden_api_policy" "$(sh_ 'settings get global hidden_api_policy')"
kv "enabled accessibility services" "$(sh_ 'settings get secure enabled_accessibility_services')"
kv "enabled notif listeners" "$(sh_ 'settings get secure enabled_notification_listeners')"
kv "sysui_qs_tiles" "$(sh_ 'settings get secure sysui_qs_tiles')"
} | tee "$OUT"

echo
echo "Audit written to: $OUT  (read-only — nothing on the phone was changed)"
echo "Upload this file back to the Claude session."
