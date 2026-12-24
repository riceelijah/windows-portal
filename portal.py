#!/usr/bin/env python3
"""Windows Portal: a free CrossOver-style bottle manager on top of Wine.

  python3 portal.py                        # the app (builds it from ui/ on first run)
  python3 portal.py setup                  # install Wine (Game Porting Toolkit) + winetricks
  python3 portal.py package [DIR]          # build "Windows Portal.app" (default ~/Applications)
  python3 portal.py new NAME [WINVER] [ENGINE]  # WINVER: win10 (default), win11, win7, winxp64...
                                           # ENGINE: wine10 (default once installed), wine (Wine 11) or gptk
  python3 portal.py engine NAME [ENGINE]   # show or switch a bottle's engine
  python3 portal.py get-engine wine10      # Wine 10 with DXMT, D3DMetal and DXVK (~250 MB)
  python3 portal.py get-engine arm64       # preview: native Apple Silicon Wine, no Rosetta (~415 MB; needs Highball.app)
  python3 portal.py graphics NAME [LAYER]  # show or set a bottle's graphics layer: dxmt, d3dmetal, dxvk, vkd3d, wined3d
  python3 portal.py accept-d3dmetal        # read and accept Apple's license, needed for d3dmetal on wine10
  python3 portal.py sync NAME [MODE]       # wine10 bottles: msync (fastest, default), esync or none (Steam's window)
  python3 portal.py display NAME [MODE]    # standard, retina (sharp, full resolution) or compact (retina, smaller text)
  python3 portal.py game NAME PROGRAM [SETTING VALUE]  # per-game: graphics LAYER|default, mouse enable|force|disable|default,
                                           # args "-dx11", hud|dlss|upscale on|off, env KEY=VALUE (KEY= removes)
  python3 portal.py report NAME PROGRAM smooth|issues|failed [NOTE]  # how a game ran; the GUI asks when one closes
  python3 portal.py reports                # what you've reported; report-url NAME PROGRAM drafts a GitHub issue
  python3 portal.py steam-repair NAME      # stop everything in the bottle, clear Steam's web cache, start Steam, check it
  python3 portal.py copy-games FROM TO     # clone C:\\Games into another bottle (e.g. a new native one)
  python3 portal.py art-key KEY            # SteamGridDB API key, for cover art of games not on Steam
  python3 portal.py winver NAME [WINVER]   # show or change the Windows version (restart its programs after)
  python3 portal.py keys NAME [on|off]     # Command as Ctrl, Option as Alt (Mac copy/paste); on for new bottles
  python3 portal.py compat GAME            # will it run? Steam app id or title, from Highball's and Bridgeplay's lists
  python3 portal.py list
  python3 portal.py catalog                # software the installer knows about
  python3 portal.py install NAME ITEM      # catalog item, or a path to an .exe/.msi/zip/7z/rar
  python3 portal.py programs NAME          # Start Menu shortcuts + added programs in a bottle
  python3 portal.py add NAME FILE [TITLE]  # add a program (e.g. a portable game) to the library
  python3 portal.py steam-sync             # clone games installed by Steam (any bottle) into the GPTK bottle
  python3 portal.py remove NAME TITLE      # remove it from the library
  python3 portal.py run NAME FILE [args]   # .exe, .msi, .bat or .lnk
  python3 portal.py app NAME FILE [TITLE]  # make a Mac app in ~/Applications/Windows Portal
  python3 portal.py config NAME            # winecfg
  python3 portal.py tricks NAME [verbs]    # winetricks (e.g. d3dx9 corefonts)
  python3 portal.py kill NAME              # force quit everything in a bottle
  python3 portal.py export NAME DEST       # writes DEST.tar.gz
  python3 portal.py store login STORE [CODE]     # epic, gog, itch or amazon; without CODE, opens the sign-in page
  python3 portal.py store logout STORE
  python3 portal.py store list STORE             # steam, epic, gog, itch or amazon: everything you own
  python3 portal.py store install STORE ID NAME  # install a game you own into bottle NAME
  python3 portal.py store play STORE ID
  python3 portal.py store mac STORE ID           # get or play the game's native Mac version (steam, epic, gog, itch)
  python3 portal.py import ARCHIVE
  python3 portal.py delete NAME

Every bottle is 64-bit and runs 32-bit programs too (WoW64); this Wine can't make pure 32-bit bottles.
Add your own installers to ~/Library/Application Support/WindowsPortal/catalog.json:
  {"My App": {"url": "https://.../setup.exe", "file": "myapp-setup.exe", "tricks": ["corefonts"]}}
"""
import base64, hashlib, json, os, platform, re, signal, struct, threading, time, zlib, plistlib, shlex, shutil, subprocess, sys, tarfile
import urllib.error, urllib.parse, urllib.request
from pathlib import Path

DATA = Path.home() / "Library/Application Support/WindowsPortal"
HOME = DATA / "bottles"
CACHE = Path.home() / "Library/Caches/WindowsPortal"
APPS = Path.home() / "Applications/Windows Portal"
WINE_VERSION = "11.18"  # Gcenx/macOS_Wine_builds, the official WineHQ macOS packages
WINE_URL = f"https://github.com/Gcenx/macOS_Wine_builds/releases/download/{WINE_VERSION}/wine-devel-{WINE_VERSION}-osx64.tar.xz"
WINE_SHA256 = "aa0ea4c82e636ae7bca2076387cb0a5affa26509ad13f119ecd0d62bd7ba6f82"
# Sikarugir's Wine 10 (built from the CrossOver tree's Mac work) plus its runtime: MoltenVK, GStreamer and the graphics
# layers (DXMT, D3DMetal, DXVK). Plain WineHQ builds lack the Mac driver hooks DXMT and D3DMetal need, and msync.
SIK = DATA / "engines/sikarugir-10.0_6"
# Preview: Highball's native Apple Silicon Wine (WineHQ 11.18 for arm64; x86 programs run through FEX, not Rosetta).
# Its loader needs Apple's cross-architecture entitlement, which only a signed app can carry: the one built into
# Windows Portal.app by scripts/build-app.sh (helper/wineloader), else the one inside Highball.app
# (docs/arm64-engine-plan.md, options B and A).
ARM = DATA / "engines/arm64-wine11.18-r1"
FROZEN = getattr(sys, "frozen", False)  # running as the app scripts/build-app.sh makes
OWN_WINELOADER = Path(sys.executable).parents[1] / "Helpers/WineLoader.app/Contents/MacOS/wine" if FROZEN else None
WINELOADER_PATHS = [Path(os.environ["WINDOWSPORTAL_WINELOADER"])] if os.environ.get("WINDOWSPORTAL_WINELOADER") else [
    *([OWN_WINELOADER] if OWN_WINELOADER else []),
    *(Path(a) / "Highball.app/Contents/Helpers/WineLoader.app/Contents/MacOS/wine" for a in ("/Applications", Path.home() / "Applications"))]
ENGINES = {  # per bottle
    "wine10": SIK / "wswine.bundle/bin/wine",
    "arm64": ARM / "engine/bin/wine",
    "wine": DATA / f"engines/wine-{WINE_VERSION}/Wine Devel.app/Contents/Resources/wine/bin/wine",
    "gptk": Path("/Applications/Game Porting Toolkit.app/Contents/Resources/wine/bin/wine64"),
}
ENGINE_NAMES = {"wine10": "Wine 10 (DXMT, D3DMetal, DXVK)", "arm64": "Native Apple Silicon (preview)",
                "wine": f"Wine {WINE_VERSION}", "gptk": "Game Porting Toolkit (DirectX 12)"}
ENGINE_AGE = {"gptk": 0, "wine10": 1, "wine": 2}  # Wine upgrades a prefix it opens; an older Wine can't open it after
GRAPHICS = {  # layers each engine can use, default first
    "wine10": ["dxmt", "d3dmetal", "dxvk", "wined3d"],
    "wine": ["wined3d", "dxvk"],  # DXVK here is experimental: these DXVK builds were made for CrossOver-tree Wine
    "gptk": ["d3dmetal"],
    "arm64": ["vkd3d", "dxvk", "wined3d"],  # no D3DMetal or DXMT on arm64; vkd3d's folder also serves DirectX 10/11
}
PINNED = {  # download: (url, sha256). Pinned, so a changed file is refused rather than run.
    "wine": (WINE_URL, WINE_SHA256),
    "wine10": ("https://github.com/Sikarugir-App/Engines/releases/download/v1.0/WS12WineSikarugir10.0_6.tar.xz",
               "9da7ee0cbf386522f3a9906943726d9c3c125dbbd9ab120e3cde80e88d6091b2"),
    "wine10-runtime": ("https://github.com/Sikarugir-App/Wrapper/releases/download/v1.0/Template-1.0.11.tar.xz",
                       "9fa15479e7ff6abd99c1d07be285fb95f41fc6991586502427152b1f7d6ccb8a"),
    "dxvk": ("https://github.com/Gcenx/DXVK-macOS/releases/download/v1.10.3-20230507-repack/dxvk-macOS-async-v1.10.3-20230507-repack.tar.gz",
             "acd1520ad105d8ef124a09c8e11a259a5dc8bdc565ad18e0e52693f9807b2477"),
    "legendary": ("https://github.com/legendary-gl/legendary/releases/download/0.21.0/legendary_macOS_arm64",
                  "28f5f7d0eb8c029679d4faaa483ec85888af17a9a75977ae9170c21d8ce3428b"),
    "nile": ("https://github.com/imLinguin/nile/releases/download/v1.2.0/nile_macOS_arm64",
             "6cc74eb19117c8c309b0b94657e1e267642a3b4840d7386a133dcf6f3bffeab0"),
    # Highball's arm64-wine11.18-r1 (highball/spike/engines/arm64-wine11.18-r1.json)
    "arm64": ("https://github.com/gauthierpiarrette/highball-engine/releases/download/engine-arm64-wine-11.18-20261015T181931Z-arm64-r1/engine-arm64-wine-11.18-20261015T181931Z-arm64-r1.tar.gz",
              "01dd2f619367968bfdd38d41042a24704c99811be5c08fc219f87c63fdb19fb0"),
    "arm64-moltenvk": ("https://github.com/gauthierpiarrette/highball-engine/releases/download/moltenvk-arm64-1.4.2-20261015T181815Z-arm64-r1/moltenvk-arm64-1.4.2-20261015T181815Z-arm64-r1.tar.gz",
                       "feaab38ab4a991f145f4db10e922d247e25c5722e0873a9285ba1cb477d18496"),
    "arm64-renderers": ("https://github.com/gauthierpiarrette/highball-engine/releases/download/renderers-arm64-20261015T181326Z-arm64-r1/renderers-arm64-20261015T181326Z-arm64-r1.tar.gz",
                        "9476a69f2b4fc63c4da25888e1d36a41e5f1884f7c39809e1c03c1c577e15136"),
}
# Wine loads its own copies of these even once Microsoft's Visual C++ runtime is installed. The native engine's
# vcruntime140_1 has no version number, so Unreal games decide the runtime is missing and ask to install it on every
# launch. Preferring Microsoft's costs nothing in a bottle without it: Wine then falls back to its own.
VCRUNTIME = ("concrt140,msvcp140,msvcp140_1,msvcp140_2,msvcp140_atomic_wait,msvcp140_codecvt_ids,"
             "vcamp140,vccorlib140,vcomp140,vcruntime140,vcruntime140_1=n,b")
D3DMETAL_LICENSE = ("D3DMetal is Apple's, from the Game Porting Toolkit. Apple's license allows non-commercial use only, "
                    "to develop, test or evaluate games on Apple hardware, and forbids modifying or redistributing it.")

# Fixes for Steam games, keyed on app id, applied when the game starts from the library (and to its clone in the
# GPTK bottle): launch arguments, environment, a graphics layer, or a warning shown before launch. Found by
# Bridgeplay (github.com/raymondchins/Bridgeplay) and PCGamingWiki; each entry says where. Add your own with the
# same shape in ~/Library/Application Support/WindowsPortal/gamefixes.json; its keys win per game
# (unreal_dx11, an Unreal game's folder in AppData/Local for fix_unreal, only works here):
#   {"1422450": {"args": ["-dx11"], "env": {"SteamDeck": "1"}, "graphics": "d3dmetal", "note": "why"}}
GAMEFIXES = {
    "1422450": {"title": "Deadlock", "args": ["-dx11", "+snd_autodetect_latency", "0", "+snd_mixahead", "0.05"],
                "note": "Direct3D 11 (its Vulkan path through MoltenVK shows a black screen) and a fixed 50 ms sound "
                        "mix-ahead: the 1 ms Source 2 autodetects under Wine crackles",
                "source": "Bridgeplay gamefixes/1422450.conf"},
    "1426210": {"title": "It Takes Two", "args": ["-dx11"], "note": "stops shader compilation stutter",
                "source": "https://www.pcgamingwiki.com/wiki/It_Takes_Two"},
    "1971870": {"title": "Mortal Kombat 1", "env": {"SteamDeck": "1"},
                "note": "controllers do nothing in game unless it believes it's on a Steam Deck",
                "source": "GE-Proton 10-10 release notes; Bridgeplay gamefixes/1971870.conf"},
    "3669870": {"title": "CONTROL Resonant", "env": {"D3DM_MTL4": "0"},
                "note": "D3DMetal's Metal 4 path draws broken 3D models; this keeps it on Metal 3",
                "source": "Bridgeplay gamefixes/3669870.conf"},
    "3764200": {"title": "Resident Evil Requiem", "args": ["/WineDetectionEnabled:False"],
                "note": "RE Engine hides DLSS and XeSS when it detects Wine",
                "source": "Bridgeplay gamefixes/3764200.conf"},
    "3017860": {"title": "DOOM: The Dark Ages", "source": "Bridgeplay compat/games.json",
                "warn": "needs hardware ray tracing, which MoltenVK doesn't expose; Bridgeplay found it won't start"},
    "2677660": {"title": "Indiana Jones and the Great Circle", "source": "Bridgeplay compat/games.json",
                "warn": "needs hardware ray tracing, which MoltenVK doesn't expose; Bridgeplay found it won't start"},
    "3110070": {"title": "Fever Meme", "unreal_dx11": "TheTrollGame", "source": "tested on the native engine",
                "note": "on the native engine, DirectX 12 runs out of video memory and its anti-aliasing blurs the "
                        "scene to one flat color; DirectX 11 does neither"},
    "546560": {"title": "Half-Life: Alyx", "warn": "VR only", "source": "Bridgeplay compat/games.json"},
}
# Environment a game's own settings may set (python3 portal.py game NAME PROGRAM env KEY=VALUE): the graphics layers'
# switches, Metal's HUD, Wine's debugging and memory knobs, what Steam games read. Nothing that picks another Wine.
GAME_ENV = ("D3DM_", "DXMT_", "DXVK_", "MVK_", "VKD3D_", "MTL_HUD_ENABLED", "WINEDEBUG", "WINE_LARGE_ADDRESS_AWARE",
            "WINE_CPU_TOPOLOGY", "SteamDeck", "ROSETTA_ADVERTISE_AVX")
GAME_SWITCHES = {  # per-game on/off settings, and what each does when on
    "hud": "Metal's performance HUD over the game (MTL_HUD_ENABLED=1).",
    "dlss": "DLSS, answered by MetalFX: the game sees an NVIDIA RTX 4090 and Apple's nvapi64 and nvngx answer it. "
            "Needs D3DMetal from Game Porting Toolkit 4. Off by default: some games then take NVIDIA-only paths.",
    "upscale": "MetalFX spatial upscaling of DXMT's swap chain (DXMT_METALFX_SPATIAL_SWAPCHAIN=1): the game renders "
               "at a lower resolution and is shown sharp.",
}

CATALOG = {
    "Steam": {"url": "https://cdn.cloudflare.steamstatic.com/client/installer/SteamSetup.exe", "file": "SteamSetup.exe", "engine": "wine", "args": ["/S"]},
    "Epic Games Launcher": {"url": "https://launcher-public-service-prod06.ol.epicgames.com/launcher/api/installer/download/EpicGamesLauncherInstaller.msi",
                            "file": "EpicGamesLauncherInstaller.msi", "engine": "wine"},
    "Battle.net": {"url": "https://www.battle.net/download/getInstallerForGame?os=win&gameProgram=BATTLENET_APP&version=Live",
                   "file": "Battle.net-Setup.exe", "engine": "wine"},
    "Firefox": {"url": "https://download.mozilla.org/?product=firefox-latest&os=win64&lang=en-US", "file": "FirefoxSetup.exe", "engine": "wine"},
    "7-Zip": {"url": "https://www.7-zip.org/a/7z2409-x64.exe", "file": "7z2409-x64.exe", "args": ["/S"]},
    # Microsoft's links to the latest. winetricks' vcrun2022 is pinned to 14.44, too old for Unreal 5.8 games (14.50).
    "Visual C++ 2015-2022 runtime": {"urls": [["https://aka.ms/vc14/vc_redist.x86.exe", "vc_redist.x86.exe"],
                                              ["https://aka.ms/vc14/vc_redist.x64.exe", "vc_redist.x64.exe"]],
                                     "args": ["/install", "/quiet", "/norestart"]},
    ".NET Framework 4.8": {"tricks": ["dotnet48"]},
    "DirectX 9 extras (d3dx9)": {"tricks": ["d3dx9"]},
    "Microsoft core fonts": {"tricks": ["corefonts"]},
}


def cfg(name):
    f = bottle(name) / "portal.json"
    return json.loads(f.read_text()) if f.exists() else {"engine": "gptk"}  # pre-engine bottles were GPTK


def set_cfg(name, **values):
    (bottle(name) / "portal.json").write_text(json.dumps({**cfg(name), **values}))


def engine(name):
    return cfg(name)["engine"]


def set_engine(name, eng):
    if eng not in ENGINES:
        sys.exit(f"unknown engine {eng!r}; choose from: {', '.join(ENGINES)}")
    if (bottle(name) / "portal.json").exists():
        old = engine(name)
        if (eng == "arm64") != (old == "arm64") and (bottle(name) / "system.reg").exists():
            sys.exit(f"{name} was set up by {ENGINE_NAMES[old]}; bottles don't move between the native engine and the "
                     f"Intel ones. Make a new bottle with the {eng} engine (python3 portal.py copy-games can bring games over).")
        if eng != "arm64" and old != "arm64" and ENGINE_AGE[eng] < ENGINE_AGE[old] and (bottle(name) / "system.reg").exists():
            sys.exit(f"{name} has been upgraded by {ENGINE_NAMES[old]}; the older Wine in {ENGINE_NAMES[eng]} can't open it "
                     f"reliably. Make a new bottle with the {eng} engine instead.")
        kill(name)  # stop the old engine's wineserver before the other one touches the bottle
    set_cfg(name, engine=eng)
    if eng == "wine10" and "sync" not in cfg(name) and steam_exe(name, "steam.exe"):
        set_cfg(name, sync="none")  # Steam's window hangs under msync/esync on this Wine
    if graphics(name) == "dxvk" and eng == "wine":
        set_graphics(name, "dxvk")


def graphics(name):
    """The bottle's graphics layer: its setting if this engine has it, else the engine's default."""
    choices = GRAPHICS[engine(name)]
    return cfg(name).get("graphics") if cfg(name).get("graphics") in choices else choices[0]


def set_graphics(name, layer):
    eng = engine(name)
    if layer not in GRAPHICS[eng]:
        sys.exit(f"{ENGINE_NAMES[eng]} can use: {', '.join(GRAPHICS[eng])}"
                 + ("; DXMT and DXVK need the wine10 engine (python3 portal.py engine NAME wine10)" if eng == "gptk" else ""))
    if layer == "d3dmetal" and eng == "wine10" and not d3dmetal_accepted():
        sys.exit("D3DMetal needs Apple's license accepted first: python3 portal.py accept-d3dmetal")
    if eng == "wine":  # DXVK's DLLs sit in the bottle; the registry picks them or Wine's own, and a game can differ
        if layer == "dxvk":
            install_dxvk(name)
        dll_overrides(name, r"HKCU\Software\Wine\DllOverrides", layer)
    set_cfg(name, graphics=layer)
    return layer  # takes effect for programs started after this


def reg(name, *args):
    return subprocess.run([wine(name), "reg", *args], env=env(name), capture_output=True, text=True)


def dll_overrides(name, key, layer):
    """Wine 11 engine: Direct3D 10/11 from DXVK's DLLs in the bottle (dxvk), Wine's own (wined3d) or, for a game's
    key, whatever the bottle uses (None). Registry, not WINEDLLOVERRIDES: the environment would beat per-game keys."""
    for dll in ("d3d11", "d3d10core"):
        if layer is None:
            reg(name, "delete", key, "/v", dll, "/f")
        else:
            reg(name, "add", key, "/v", dll, "/t", "REG_SZ", "/d", "native,builtin" if layer == "dxvk" else "builtin", "/f")


DISPLAY = {"standard": ("n", 96), "retina": ("y", 192), "compact": ("y", 144)}  # Mac driver RetinaMode, Windows DPI


def display(name, mode=None):
    """Retina mode renders at the screen's full resolution (sharp, slower); its DPI keeps text a normal size.
    Restart the bottle's programs afterwards."""
    if mode:
        if mode not in DISPLAY:
            sys.exit(f"display: use {', '.join(DISPLAY)}")
        retina, dpi = DISPLAY[mode]
        reg(name, "add", r"HKCU\Software\Wine\Mac Driver", "/v", "RetinaMode", "/t", "REG_SZ", "/d", retina, "/f")
        reg(name, "add", r"HKCU\Control Panel\Desktop", "/v", "LogPixels", "/t", "REG_DWORD", "/d", str(dpi), "/f")
        set_cfg(name, display=mode)
    return cfg(name).get("display", "standard")


def program_exe(name, target):
    """The .exe a library entry starts (a shortcut's target), whose file name Wine's per-program settings key on."""
    if str(target).lower().endswith(".lnk"):
        target = lnk_target(target) or target
    return Path(str(target).replace("\\", "/")).name


def game_settings(name, target):
    return cfg(name).get("games", {}).get(program_exe(name, target).lower(), {})


def gamefix(appid):
    """The fix for a Steam app id: the built-in one with the keys of your gamefixes.json entry on top; {} if none."""
    if not appid:
        return {}
    f = DATA / "gamefixes.json"
    try:
        mine = json.loads(f.read_text()) if f.exists() else {}
    except ValueError:
        mine = {}
    return {**GAMEFIXES.get(str(appid), {}), **(mine.get(str(appid)) or {})}


def appid_for(name, target):
    """Steam app id of a program: a game under the bottle's Steam library, or a clone with steam_appid.txt beside its
    exe (steam-sync leaves one); else None."""
    if appid := steam_appid(name, target):
        return appid
    marker = Path(str(target)).parent / "steam_appid.txt" if "/" in str(target) else None
    try:
        return (marker.read_text().strip() or None) if marker and marker.is_file() else None
    except OSError:
        return None


def game_layer(name, target=None):
    """The graphics layer a program runs with: its own setting, else its Steam fix's, else the bottle's. Per-game
    layers ride in the environment, which wine10's and arm64's layers (folders of DLLs) are picked from."""
    if target and (eng := engine(name)) in ("wine10", "arm64"):
        for want in (game_settings(name, target).get("graphics"), gamefix(appid_for(name, target)).get("graphics")):
            if want in GRAPHICS[eng] and (want != "d3dmetal" or d3dmetal_accepted()):
                return want
    return graphics(name)


def game_env(name, target):
    """({env}, [DLL overrides], [args]) a program adds to its bottle's: its Steam fix first, then its own settings."""
    fix, own = gamefix(appid_for(name, target)), game_settings(name, target)
    env, overrides, args = dict(fix.get("env") or {}), [], list(fix.get("args") or [])
    layer = game_layer(name, target)
    if own.get("hud") == "on":
        env["MTL_HUD_ENABLED"] = "1"
    if own.get("upscale") == "on" and layer == "dxmt":
        env["DXMT_METALFX_SPATIAL_SWAPCHAIN"] = "1"
    if own.get("dlss") == "on" and layer == "d3dmetal":
        # Games offer DLSS only on an NVIDIA adapter, so D3DMetal reports one (an RTX 4090's IDs), and Apple's nvapi64
        # and nvngx, Game Porting Toolkit 4's answer to DLSS through MetalFX, are turned on for this game.
        for k, v in (("D3DM_VENDOR_ID", "0x10de"), ("D3DM_DEVICE_ID", "0x2684"),
                     ("D3DM_DEVICE_DESCRIPTION", "NVIDIA GeForce RTX 4090")):
            env.setdefault(k, v)
        overrides.append("nvapi64,nvngx=b")
    env.update(own.get("env") or {})  # a variable set by hand wins over the switches and the fix
    if own.get("args"):
        args += shlex.split(own["args"])
    return env, overrides, args


def describe_fix(fix):
    """'-dx11 SteamDeck=1 graphics d3dmetal: why' for a game's fix; '' if it only warns or is empty."""
    bits = [*fix.get("args", []), *(f"{k}={v}" for k, v in (fix.get("env") or {}).items())]
    if fix.get("graphics"):
        bits.append(f"graphics {fix['graphics']}")
    if fix.get("unreal_dx11"):
        bits.append("DirectX 11")
    return (" ".join(bits) + (f": {fix['note']}" if fix.get("note") else "")) if bits else ""


def describe_game(name, target):
    """One line of what a program runs with beyond its bottle's settings: its own, then its fix; '' if nothing."""
    own = game_settings(name, target)
    parts = [f"{k} {v}" for k, v in own.items() if k != "env"] + [f"{k}={v}" for k, v in (own.get("env") or {}).items()]
    if fix := describe_fix(gamefix(appid_for(name, target))):
        parts.append("built-in fix " + fix)
    return ", ".join(parts)


def set_game(name, target, setting=None, value=None):
    """Per-game settings, keyed on the program's .exe so they also apply when Steam or a launcher starts it:
    graphics (a layer, or default for the bottle's), mouse (enable, force or disable warping the pointer: try force
    for games whose camera spins or that lose the mouse), args (launch arguments, quoted as one string), hud, dlss
    and upscale (on or off, see GAME_SWITCHES) and env (KEY=VALUE; KEY= removes it). default resets a setting."""
    exe = program_exe(name, target)
    games = cfg(name).get("games", {})
    mine = games.get(exe.lower(), {})
    if not setting:
        return mine
    if value is None:
        sys.exit(f"{setting}: needs a value (default resets it)")
    app = rf"HKCU\Software\Wine\AppDefaults\{exe}"
    if setting == "graphics":
        if value != "default" and value not in GRAPHICS[engine(name)]:
            sys.exit(f"graphics: {', '.join(GRAPHICS[engine(name)])} or default")
        if value == "d3dmetal" and engine(name) == "wine10" and not d3dmetal_accepted():
            sys.exit("D3DMetal needs Apple's license accepted first: python3 portal.py accept-d3dmetal")
        if engine(name) == "wine":
            if value == "dxvk":
                install_dxvk(name)
            dll_overrides(name, app + r"\DllOverrides", None if value == "default" else value)
    elif setting == "mouse":
        if value not in ("enable", "force", "disable", "default"):
            sys.exit("mouse: enable, force, disable or default")
        if value == "default":
            reg(name, "delete", app + r"\DirectInput", "/v", "MouseWarpOverride", "/f")
        else:
            reg(name, "add", app + r"\DirectInput", "/v", "MouseWarpOverride", "/t", "REG_SZ", "/d", value, "/f")
    elif setting == "args":
        try:
            shlex.split(value)
        except ValueError as e:
            sys.exit(f"args: {e}")
    elif setting in GAME_SWITCHES:
        if value not in ("on", "off", "default"):
            sys.exit(f"{setting}: on, off or default")
        if value == "on" and (need := {"upscale": "dxmt", "dlss": "d3dmetal"}.get(setting)) not in (None, *GRAPHICS[engine(name)]):
            sys.exit(f"{setting} needs {need}, which {ENGINE_NAMES[engine(name)]} doesn't have")
        value = "default" if value == "off" else value  # off is what a game gets with no setting
    elif setting == "env":
        if value != "default":
            key, _, val = value.partition("=")
            if "=" not in value or not key.startswith(GAME_ENV) or not val.isprintable():
                sys.exit(f"env: KEY=VALUE, where KEY starts with one of {', '.join(GAME_ENV)}; KEY= removes it")
            envs = {k: v for k, v in mine.get("env", {}).items() if k != key}
            if val:
                envs[key] = val
            value = envs or "default"
    else:
        sys.exit("game settings: graphics, mouse, args, env, " + ", ".join(GAME_SWITCHES))
    if value == "default":
        mine.pop(setting, None)
    else:
        mine[setting] = value
    games[exe.lower()] = mine
    set_cfg(name, games={k: v for k, v in games.items() if v})
    return mine


def d3dmetal_accepted():
    f = DATA / "licenses.json"
    return f.exists() and json.loads(f.read_text()).get("d3dmetal")


def accept_d3dmetal(ask=True):
    if ask:
        print(D3DMETAL_LICENSE, f"\nFull text: {SIK / 'Frameworks/renderer/d3dmetal/License.rtf'}")
        if input("Type yes to accept: ").strip().lower() != "yes":
            sys.exit("not accepted")
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "licenses.json").write_text(json.dumps({"d3dmetal": time.strftime("%Y-%m-%d")}))


def sync_mode(name, mode=None):
    """wine10 only. msync is fastest for games, but Steam's own window hangs under msync/esync on this Wine
    (Highball's Steam recipe), so bottles that run Steam's window use none. Restart the bottle's programs after."""
    if engine(name) != "wine10":
        sys.exit("sync modes apply to wine10 bottles")
    if mode:
        if mode not in ("msync", "esync", "none"):
            sys.exit("sync: use msync, esync or none")
        kill(name)  # the wineserver fixes the mode when it starts
        set_cfg(name, sync=mode)
    return cfg(name).get("sync", "msync")


def wine(name):
    eng = engine(name)
    if eng == "arm64":
        link_wineloader()  # Highball.app may have moved or updated since the last launch
        patch_moltenvk()  # engines installed before this fix existed
    p = ENGINES[eng]
    if not p.exists():
        sys.exit(f"{ENGINE_NAMES[eng]} isn't installed. Run: python3 portal.py "
                 + ("get-engine arm64" if eng == "arm64" else "get-engine wine10" if eng == "wine10" else "setup"))
    return str(p)


def wineloader():
    """The first signed Wine loader that can run the native engine, or None."""
    return next((p for p in WINELOADER_PATHS if p.is_file() and (p != OWN_WINELOADER or entitled(p))), None)


def entitled(loader):
    """Whether a loader carries the cross-architecture entitlement. A development build of Windows Portal.app (no
    provisioning profile) has a helper without it, which can't run x86 code; Highball's is then the fallback."""
    out = subprocess.run(["codesign", "-d", "--entitlements", "-", "--xml", str(loader.parents[2])],
                         capture_output=True, text=True).stdout
    return "cross-architecture-support" in out


def arm64_missing():
    """Why the native engine can't run on this Mac, or None."""
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        return "the native engine is for Apple Silicon Macs"
    # The signed loader sets memory ordering per thread, which macOS has allowed since 26.5 (Highball's helper says so)
    if tuple(int(x) for x in ((platform.mac_ver()[0] or "0") + ".0").split(".")[:2]) < (26, 5):
        return "the native engine needs macOS 26.5 or later"
    if not wineloader():
        return ("the native engine needs a signed Wine loader: use a release build of Windows Portal.app, install Highball "
                "(gethighball.com), or set WINDOWSPORTAL_WINELOADER to a signed loader")
    return None


def link_wineloader():
    """Points the engine's loaders at the signed one: lib/wine/aarch64-unix/wine -> the helper, bin/wine -> that.
    The helper finds ntdll.so beside each symlink it was started through, so nothing is copied into Highball.app.
    The engine's own unsigned loaders are kept as *.unsigned."""
    helper = wineloader()
    if not helper or not (ARM / "engine").is_dir():
        return
    for link, target in ((ARM / "engine/lib/wine/aarch64-unix/wine", str(helper)),
                         (ARM / "engine/bin/wine", "../lib/wine/aarch64-unix/wine")):
        if link.is_symlink():
            if os.readlink(link) == target:
                continue
            link.unlink()
        elif link.exists():
            link.replace(link.with_name("wine.unsigned"))
        link.symlink_to(target)


# Same-length edits to the native engine's MoltenVK. To zero a compute shader's shared memory it writes Metal code that
# uses gl_WorkGroupSize without declaring it, so the shader never compiles: Megabonk's ambient occlusion turned the whole
# scene black. Here thread 0 clears all of it and the others one word each, which needs no size but is a bit slower.
# hb3 tags MoltenVK's shader cache, which keeps the broken code; under a new tag it starts a fresh one.
MOLTENVK_FIXES = ((b" = gl_WorkGroupSize.x * gl_WorkGroupSize.y * gl_WorkGroupSize.z;\0",
                   b" = gl_LocalInvocationIndex ? 1u << 30 : 1u;"), (b"\0hb3\0", b"\0wp3"))


def patch_moltenvk():
    """Applies MOLTENVK_FIXES to the installed native engine; leaves a MoltenVK that's already patched or different alone."""
    lib = ARM / "engine/lib/libMoltenVK.dylib"
    data = lib.read_bytes() if lib.exists() else b""
    if any(data.count(old) != 1 for old, _ in MOLTENVK_FIXES):
        return
    for old, new in MOLTENVK_FIXES:
        data = data.replace(old, new.ljust(len(old) - 1) + b"\0")
    tmp = lib.with_name(f"libMoltenVK.{os.getpid()}.part")  # swapped in whole, so a running game keeps the one it opened
    tmp.write_bytes(data)
    tmp.chmod(0o755)
    signed = subprocess.run(["codesign", "-f", "-s", "-", "-i", "libMoltenVK", str(tmp)], capture_output=True).returncode == 0
    tmp.replace(lib) if signed else tmp.unlink()  # macOS kills a program that loads a library whose signature is stale


# Unreal fills its color grading table with a geometry shader, which Metal doesn't have, so the 3D scene comes out black
# behind a working menu. Its compute path does the same job without one. Every Unreal game reads UserEngine.ini.
UNREAL_COMPUTE = "[SystemSettings]\nr.PostProcessing.PreferCompute=1\n"
UNREAL_DX11 = "[/Script/WindowsTargetPlatform.WindowsTargetSettings]\nDefaultGraphicsRHI=DefaultGraphicsRHI_DX11\n"


def fix_unreal(name):
    """Writes the Unreal settings the native engine needs into a bottle, leaving files that already exist alone. They're
    files and not launch arguments so they also apply to games started from Steam's own window."""
    if engine(name) != "arm64":
        return
    games = [f["unreal_dx11"] for f in GAMEFIXES.values() if "unreal_dx11" in f]
    for local in (bottle(name) / "drive_c/users").glob("*/AppData/Local"):
        files = {local / "Unreal Engine/Engine/Config/UserEngine.ini": UNREAL_COMPUTE,
                 **{local / g / "Saved/Config/Windows/Engine.ini": UNREAL_DX11 for g in games}}
        for file, text in files.items():
            if not file.exists():
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(text)
                file.chmod(0o444)  # shipped games delete a writable Engine.ini when they start


def bottle(name, exists=True):
    if not name or "/" in name or name.startswith("."):
        sys.exit(f"bad bottle name: {name!r}")
    if exists and not (HOME / name).is_dir():
        sys.exit(f"no bottle {name}")
    return HOME / name


def wine_env(name, target=None):
    # Speed/memory: no debug logging, esync/msync instead of wineserver round-trips for every lock,
    # no winemenubuilder (it spawns per install and litters ~/.local), AVX advertised to Rosetta for games.
    extra, overrides = engine_env(name, target)
    own, own_overrides, _ = game_env(name, target) if target else ({}, [], [])  # the game's fix and settings win
    return {"WINEPREFIX": str(bottle(name)), "WINEDEBUG": "-all", "WINEESYNC": "1", "WINEMSYNC": "1",
            # gameoverlayrenderer: Steam's in-game overlay hangs games under Wine (Portal spun at 100% CPU, no window).
            # Steam passes its environment to the games it launches, so this covers them too.
            "WINEDLLOVERRIDES": ";".join([os.environ.get("WINEDLLOVERRIDES", "winemenubuilder.exe=d;gameoverlayrenderer=d"),
                                          VCRUNTIME, *overrides, *own_overrides]),
            **({} if engine(name) == "arm64" else {"ROSETTA_ADVERTISE_AVX": "1"}), **extra, **own}


def engine_env(name, target=None):
    """({env}, [DLL overrides]) for the bottle's engine and graphics layer, or the game's own layer on wine10 or arm64."""
    eng, env, overrides = engine(name), {}, []
    layer = game_layer(name, target)
    if eng == "wine10":
        fw = SIK / "Frameworks"
        gst = fw / "GStreamer.framework/Versions/1.0/lib"
        env = {"DYLD_FALLBACK_LIBRARY_PATH": f"{fw}:{gst}", "DYLD_FALLBACK_FRAMEWORK_PATH": str(fw),
               "GST_PLUGIN_PATH": f"{gst}/gstreamer-1.0",
               "CX_FWD_COMPAT_GL_CTX": "1"}  # GL 3.2+ core contexts without the forward-compatible bit work too
        mode = cfg(name).get("sync", "msync")
        env.update(WINEMSYNC="1" if mode == "msync" else "0", WINEESYNC="1" if mode == "esync" else "0")
        # Layers are folders of DLLs this Wine searches before its own. d9vk (DXVK's Direct3D 9) rides along with the
        # Metal layers, which have no Direct3D 9 of their own; 64-bit-only D3DMetal falls back to DXMT for 32-bit games.
        layers = {"dxmt": ["dxmt", "d9vk"], "d3dmetal": ["d3dmetal", "dxmt", "d9vk"], "dxvk": ["d9vk", "dxvk"]}.get(layer, [])
        if layers:
            env["WINEDLLPATH_PREPEND"] = ":".join(str(fw / "renderer" / l / "wine") for l in layers)
        if layer == "d3dmetal":
            ext = fw / "renderer/d3dmetal/external"
            env.update(CX_D3DMETALPATH=str(ext), DYLD_FALLBACK_LIBRARY_PATH=f"{env['DYLD_FALLBACK_LIBRARY_PATH']}:{ext}",
                       DYLD_FALLBACK_FRAMEWORK_PATH=f"{fw}:{ext}")
        if layer == "dxvk":
            overrides.append("dxgi,d3d9,d3d10core,d3d11=n,b")
    elif eng == "arm64":
        env = {"GST_PLUGIN_PATH": str(ARM / "frameworks/GStreamer.framework/Versions/1.0/lib/gstreamer-1.0"),
               "MVK_CONFIG_SHADER_SOURCE_COMPRESSION_ALGORITHM": "1",  # the shader cache it keeps stays small
               "MVK_CONFIG_RESUME_LOST_DEVICE": "1", "DXVK_RELAX_FEATURES": "1"}
        if layer in ("vkd3d", "dxvk"):
            env["WINEDLLPATH_PREPEND"] = str(ARM / "renderers" / layer / "wine")
        if layer == "vkd3d":  # MoltenVK reports neither feature level nor shader model honestly: declare D3DMetal's
            overrides.append("dxgi,d3d11,d3d10core,d3d12,d3d12core=n,b")
            # vkd3d won't create its cache folder ("Failed to open stream archive write file") and recompiles every run
            (HOME / name / "drive_c/vkd3d-cache/arm64-wine11.18-r1").mkdir(parents=True, exist_ok=True)
            env.update(VKD3D_RELAX_DEVICE_CAPS="1", VKD3D_FEATURE_LEVEL="12_0", VKD3D_SHADER_MODEL="6_6",
                       VKD3D_SHADER_CACHE_PATH="C:\\vkd3d-cache\\arm64-wine11.18-r1")  # per engine build, in the bottle
        elif layer == "dxvk":
            overrides.append("dxgi,d3d10core,d3d11=n,b")  # Direct3D 9 stays Wine's own on this line
    return env, overrides


def fetch(what):
    """Downloads a PINNED file and checks its SHA-256."""
    url, sha = PINNED[what]
    f = download(url, Path(urllib.parse.urlparse(url).path).name)
    h = hashlib.sha256()
    with open(f, "rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    if h.hexdigest() != sha:
        f.unlink()
        sys.exit(f"{Path(f).name} failed its checksum; deleted it, try again")
    return f


def get_engine(eng="wine10"):
    """Installs the wine10 engine (Sikarugir's Wine 10 and its runtime: MoltenVK, GStreamer, graphics layers), or the
    native arm64 preview."""
    if eng == "arm64":
        return get_arm64()
    if eng != "wine10":
        sys.exit("get-engine installs wine10 or arm64; the others come with: python3 portal.py setup")
    if ENGINES["wine10"].exists():
        return
    tmp = SIK.with_name(SIK.name + ".part")  # renamed when complete, so a half-unpacked engine never looks installed
    shutil.rmtree(tmp, ignore_errors=True)
    (tmp / "Frameworks").mkdir(parents=True)
    for part, dest, only in (("wine10", tmp, []),
                             ("wine10-runtime", tmp / "Frameworks", ["--strip-components", "3", "Template-1.0.11.app/Contents/Frameworks"])):
        f = fetch(part)
        subprocess.run(["tar", "-xf", str(f), "-C", str(dest), *only], check=True)
        f.unlink()
    tmp.rename(SIK)


def get_arm64():
    if why := arm64_missing():
        sys.exit(why)
    if not ENGINES["arm64"].exists():
        tmp = ARM.with_name(ARM.name + ".part")
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        for part in ("arm64", "arm64-moltenvk", "arm64-renderers"):
            f = fetch(part)
            dest = tmp / "moltenvk" if part == "arm64-moltenvk" else tmp
            dest.mkdir(exist_ok=True)
            subprocess.run(["tar", "-xf", str(f), "-C", str(dest)], check=True)
            f.unlink()
        # Highball's patched MoltenVK replaces the archive's: winevulkan opens the one in engine/lib on this line
        (tmp / "moltenvk/lib/libMoltenVK.dylib").replace(tmp / "engine/lib/libMoltenVK.dylib")
        shutil.rmtree(tmp / "moltenvk")
        for f in tmp.rglob("._*"):  # AppleDouble leftovers from the archive make GStreamer log a warning per plugin
            f.unlink()
        tmp.rename(ARM)
    link_wineloader()
    patch_moltenvk()


def copy_games(src, dest):
    """Clones a bottle's C:\\Games into another (APFS copy-on-write: instant, no extra disk). For moving to the native
    engine, whose bottles can't be converted. Installers and Steam libraries still need setting up in the new one."""
    s, d = bottle(src) / "drive_c/Games", bottle(dest) / "drive_c/Games"
    if not s.is_dir():
        sys.exit(f"{src} has no C:\\Games")
    d.mkdir(parents=True, exist_ok=True)
    for game in s.iterdir():
        if not (d / game.name).exists():
            subprocess.run(["cp", "-cR", str(game), str(d / game.name)], check=True)
            if exe := main_exe(d / game.name):
                add_program(dest, str(exe), game.name)
    return sorted(p.name for p in d.iterdir())


def install_dxvk(name):
    """Puts DXVK-macOS's DLLs in a Wine 11 bottle; engine_env decides per launch whether they're used."""
    src = DATA / "engines/dxvk-macos-1.10.3"
    if not src.exists():
        f = fetch("dxvk")
        tmp = src.with_name(src.name + ".part")
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        subprocess.run(["tar", "-xf", str(f), "-C", str(tmp), "--strip-components", "1"], check=True)
        f.unlink()
        tmp.rename(src)
    for arch, sysdir in (("x64", "system32"), ("x32", "syswow64")):
        for dll in (src / arch).glob("*.dll"):
            shutil.copy(dll, bottle(name) / "drive_c/windows" / sysdir / dll.name)


def env(name, target=None):
    return {**os.environ, **wine_env(name, target)}


def setup():
    # Both engines are Intel builds; without Rosetta every wine call fails with "bad CPU type".
    if platform.machine() == "arm64" and subprocess.run(["arch", "-x86_64", "/usr/bin/true"], capture_output=True).returncode:
        subprocess.run(["softwareupdate", "--install-rosetta", "--agree-to-license"], check=True)
    # Homebrew's own Wine casks were disabled 2026-09-01 (Gatekeeper); Gcenx's GPTK build still installs.
    subprocess.run(["brew", "tap", "gcenx/wine"], check=True)
    subprocess.run(["brew", "trust", "gcenx/wine"], check=True)
    subprocess.run(["brew", "install", "--cask", "game-porting-toolkit"], check=True)
    subprocess.run(["brew", "install", "winetricks"], check=True)
    if not ENGINES["wine"].exists():
        tarball = fetch("wine")
        dest = DATA / f"engines/wine-{WINE_VERSION}"
        dest.mkdir(parents=True, exist_ok=True)
        subprocess.run(["tar", "-xf", str(tarball), "-C", str(dest)], check=True)
        tarball.unlink()
    get_engine("wine10")


def bottles():
    return sorted(p.name for p in HOME.iterdir() if p.is_dir()) if HOME.exists() else []


def new(name, winver="win10", eng=None):
    p = bottle(name, exists=False)
    eng = eng or next((e for e in ("wine10", "wine") if ENGINES[e].exists()), "gptk")
    if p.exists():
        sys.exit(f"bottle {name} already exists")
    if not ENGINES.get(eng, Path("/nonexistent")).exists():
        sys.exit(f"engine {eng!r} isn't available; choose from: {', '.join(e for e, p in ENGINES.items() if p.exists())}")
    p.mkdir(parents=True)
    set_engine(name, eng)
    w = wine(name)
    subprocess.run([w, "wineboot", "--init"], env=env(name), check=True)
    subprocess.run([w, "winecfg", "-v", winver], env=env(name), check=True)
    keys(name, True)


MAC_KEYS = ("LeftCommandIsCtrl", "RightCommandIsCtrl", "LeftOptionIsAlt", "RightOptionIsAlt")


def keys(name, on=None):
    """Shows or sets whether Command acts as Ctrl (so ⌘C/⌘V/⌘A work) and Option as Alt.
    Wine's default makes Command act as Alt; Option is remapped too, else Alt is unreachable."""
    k = r"HKCU\Software\Wine\Mac Driver"
    if on is None:
        out = subprocess.run([wine(name), "reg", "query", k, "/v", MAC_KEYS[0]], env=env(name), capture_output=True, text=True).stdout
        return "on" if re.search(r"REG_SZ\s+y", out) else "off"
    if isinstance(on, str):
        on = {"on": True, "off": False}.get(on) if on in ("on", "off") else sys.exit("keys: use on or off")
    for v in MAC_KEYS:  # REG_SZ "y"/"n": the Mac driver ignores a DWORD here
        subprocess.run([wine(name), "reg", "add", k, "/v", v, "/t", "REG_SZ", "/d", "y" if on else "n", "/f"],
                       env=env(name), check=True, capture_output=True)
    return "on" if on else "off"  # applies to programs started after this


def winver(name, ver=None):
    """Shows or sets the Windows version the bottle reports (e.g. win10, win11, win7)."""
    if ver:
        subprocess.run([wine(name), "winecfg", "-v", ver], env=env(name), check=True)
        return ver
    # Ask Wine, not system.reg: the file is only rewritten when the bottle's wineserver exits.
    out = subprocess.run([wine(name), "reg", "query", r"HKLM\Software\Microsoft\Windows NT\CurrentVersion", "/v", "ProductName"],
                         env=env(name), capture_output=True, text=True).stdout
    return next((l.split("REG_SZ", 1)[1].strip() for l in out.splitlines() if "REG_SZ" in l), "unknown")


# Steam's Chromium UI paints from its GPU process into a window the browser process owns, and Wine's Mac
# driver never shows another process's drawing, so the window stays black. This stand-in for
# steamwebhelper.exe (steamwebhelper.c; x86_64-w64-mingw32-gcc -Os -s -nostdlib -e start -mwindows
# steamwebhelper.c -lkernel32) runs the real one as steamwebhelper_real.exe with --in-process-gpu.
WEBHELPER = zlib.decompress(base64.b64decode(
    "eNrtV0Fs21QY/u22Udc2XYDlwAHhVUaUw0wzBJomwVqStA/I0mjJFmmqhJ3EaTwldmQ7Img9AN0mWZWlCiRuu3DlghDS2opDxATdDpOgSJu0yx"
    "AHEBqg0R1WcTH/83tZ6ehAiMPQli96/t7//b//9/s9Pzs+enIZ+gCgH1sQAKwAwyT8M97BNvr02ih8tufK/hUhc2V/oWY4UtO25m2tIZU107Rc"
    "qaRLdsuUDFNKzealhlXRlWh0SOY5cmmAyrkIfLDvm1PdvLdAEYdF8fmwqCFanAAQA9awNAF4X2R1UwxQg6IphOLpNHWraEhMj3Wzx+6xd3SBni"
    "KJf7InAEbgv2MZ89b+xq+4ettFDseO8QXp3xmDV6IqdkVzNTb34aXR+MGdcbh2k0qTxY3wawjjhnaJa7O4WHfRadzILnElxwmHFHFKc/e9HzqK"
    "wfKF16GytYDRv+aDHv4XOF48kSfv/tzGlSL+i78eEWBqhW63xGXibQbx8zkB9fjVveheevkCWl6H+JnpreBaEG9Sp3exunhorCVVl5IiWbwoVs"
    "923Eh1cWus9Qvx89Qke9PXb0ard/puBG6Ehty8Tfzo2SOY0tusrg+8hb0xCK7hAFk23Gk6nB9V0YGydx37Bdb342XmS4V2YgPr9D+Xv6NPr/il"
    "WQFW6YNlanUZjxn/TOgg3peJztoe7N3+mHg/EX9BXlg/I9/iO4idl+isPol2OnEZg/yUrKYTHeL9RryUTKjdxqG/foUmS8mTic46KjVg5iF6mE"
    "BlnN7ryJIQljOFacnSU6/SqqiCE5MmSwVZxSKC+BOhNyPXgvgk76prAcW2TfyCPIcJ51jCQdRRngu+Xb6L4JkxVCk/zlnkvJll/D3nDc5fcP6U"
    "80ec3+f8Hmc75N4OebjxJtiggwZ1UJDb2OhmpBvjAP4MMPHYxBgLyuhz8HcA5lFp8fNnksnD0vhM9vhzUuIl5aAycU/+gON+dg8PGPjiv/AY9N"
    "7IjyiE4QgMC/hXe6JPFZtCrjcjjxbGVWH7UVASwu+U3bDF9X0a43HOhzkTzic5Nzmf4/wh5084f8V5QxMeyDjPwpTjGPNmzrbKuuMUrNet0mzp"
    "lF7Gj7AfIWnrmqvflYoAv3ONx6OyIKTbhsttuCPM6G7SajQ0s5IxTL0IqogKDUniJ283DM5T9ahVadX1aaOuZ7UGhsIP/cd0p9XQCzUcpAJwYi"
    "Cvu6+ZVctuaK5hmdvFDUaKmuFOW3beMOfrOlerkbrj2mWNVmqxfvPtYvd79t+0N9LHsunMCweVSr3e2x0PP/4AUWqD+g=="))


def steam_flags(name):
    """Extra Steam switches per engine. On the native engine Steam's browser composites through d3d11 on vkd3d and
    MoltenVK, which flashes the window black; software compositing doesn't. Only Steam's own window is affected."""
    return ("-cef-disable-gpu-compositing",) if engine(name) == "arm64" else ()


def steam_exe(name, target):
    """The bottle's steam.exe if target launches Steam (its shortcut or exe), else None."""
    exe = bottle(name) / "drive_c/Program Files (x86)/Steam/steam.exe"
    return exe if Path(target).stem.lower() == "steam" and exe.exists() else None


def fix_steam(name):
    """Puts the webhelper stand-in in place; Steam updates overwrite it, so this runs on every launch."""
    d = bottle(name) / "drive_c/Program Files (x86)/Steam/bin/cef/cef.win64"
    if (w := d / "steamwebhelper.exe").exists() and w.read_bytes() != WEBHELPER:
        w.replace(d / "steamwebhelper_real.exe")
        w.write_bytes(WEBHELPER)


def guard_webhelper(name, secs=600):
    """Steam updates itself after it starts and puts its real webhelper back, so its window stays black until the next
    launch. For a while after launching Steam, puts the stand-in back and stops the real one; Steam restarts it."""
    w = bottle(name) / "drive_c/Program Files (x86)/Steam/bin/cef/cef.win64/steamwebhelper.exe"

    def watch():
        end = time.time() + secs
        while time.time() < end:
            time.sleep(5)
            if w.exists() and w.stat().st_size != len(WEBHELPER):
                time.sleep(10)  # the update writes its files, then restarts Steam: let it finish
                fix_steam(name)
                for pid, exe, _ in procs(exe_pids(name)):
                    if exe == "steamwebhelper.exe":
                        try:
                            os.kill(pid, 9)
                        except OSError:
                            pass
    t = threading.Thread(target=watch, daemon=True)
    t.start()
    return t


def steam_elsewhere(name):
    """Another bottle whose Steam is running, or None. Two at once starve each other: on the native engine Steam then
    restarts its webhelper every minute or so, redrawing its window each time."""
    return next((b for b in bottles() if b != name and any(exe == "steam.exe" for _, exe, _ in procs(exe_pids(b)))), None)


def steam_appid(name, target):
    """Steam's app id if target is a game under the bottle's Steam library, else None."""
    p = str(Path(target).resolve())
    return next((a for a, _, folder, *_ in steam_games(name) if p.startswith(f"{folder.resolve()}/")), None) \
        if "/steamapps/common/" in p else None


def run(name, exe, *args, wait=True):
    if hit := launcher_app_of(name, exe):  # Epic and Amazon games need a fresh login token or their store's variables
        proc = (epic_launch if hit[0] == "epic" else amazon_launch)(name, hit[1], *args)
        return proc.wait() if wait else proc
    w, game = wine(name), exe
    reap(name)
    fix_unreal(name)
    args = (*args, *game_env(name, exe)[2])  # the game's launch arguments: its fix's, then its own settings'
    if appid := steam_appid(name, exe):  # Steam games launch through Steam: it adds their launch options and DRM
        exe, args = "steam.exe", ("-applaunch", appid, *args)  # Steam hands what follows the app id to the game
    if steam := steam_exe(name, exe):  # -noverifyfiles: else Steam "repairs" the stand-in at startup
        fix_steam(name)
        guard = guard_webhelper(name)
        # ...but not before Steam's first update: with the flag, a fresh install shows "Fatal Error" and stops
        exe, args = str(steam), (("-noverifyfiles",) if (steam.parent / "steamui.dll").exists() else ()) + steam_flags(name) + tuple(args)
    low = exe.lower()
    cmd = ([w, "msiexec", "/i", exe] if low.endswith(".msi") else
           [w, "start", "/unix", exe] if low.endswith(".lnk") else [w, exe])
    # A game's own graphics layer (wine10, arm64) rides in the environment: through Steam it applies if this starts Steam.
    proc = subprocess.Popen([*cmd, *args], env=env(name, game), cwd=Path(exe).parent if os.path.exists(exe) else None)
    if not wait:
        return proc
    rc = proc.wait()
    if steam:  # Steam restarts itself after an update, which ends proc: keep the guard alive while Steam runs
        time.sleep(15)
        while guard.is_alive() and any(e == "steam.exe" for _, e, _ in procs(exe_pids(name))):
            time.sleep(5)
    return rc


def tricks(name, *verbs):
    bottle(name)
    wt = shutil.which("winetricks") or sys.exit("winetricks not found. Run: python3 portal.py setup")
    subprocess.run([wt, *(verbs or ["--gui"])], env={**env(name), "WINE": wine(name)})


def kill(name):
    """Stops everything running in a bottle: wineserver -k, then whatever outlived it (a hung Steam webhelper, a
    game stuck at exit keeps the Mac awake and the battery draining)."""
    try:
        w = wine(name)
    except SystemExit:
        return  # engine not installed, so nothing of this bottle can be running
    try:
        subprocess.run([str(Path(w).with_name("wineserver")), "-k"], env=env(name), timeout=5)
    except subprocess.TimeoutExpired:
        pass
    for sig, wait in ((15, 2), (9, 1)):  # SIGTERM, then SIGKILL
        if not (left := bottle_pids(name)):
            return
        for pid in left:
            try:
                os.kill(pid, sig)
            except OSError:
                pass
        time.sleep(wait)


# Windows programs that only serve others: Wine's services and Steam's helpers. Left alone, they mean what they served
# has gone (a Steam that quit but whose webhelper hung keeps the wineserver up and its icons in the Dock).
HELPERS = {"steamwebhelper.exe", "steamservice.exe", "steamerrorreporter.exe", "gameoverlayui.exe", "winedevice.exe",
           "services.exe", "lsass.exe", "plugplay.exe", "svchost.exe", "rpcss.exe", "explorer.exe", "conhost.exe", "start.exe"}


def reap(name):
    """Kills Windows programs that outlived their bottle's wineserver (a Steam whose wineserver died: without it they
    can't run, and each sits in the Dock as a dead "wineloader"), or that outlived what they served: only helpers
    left, none started in the last minute (so a program that's still starting isn't caught)."""
    if not (pids := exe_pids(name)):
        return
    if not wine_pids(name) or all(n in HELPERS and age > 60 for _, n, age in procs(pids)):
        kill(name)


def procs(pids):
    """(pid, lowercase .exe name, seconds running) for each pid still alive."""
    out = subprocess.run(["ps", "-o", "pid=,etime=,command=", "-p", ",".join(map(str, pids))], capture_output=True, text=True).stdout
    res = []
    for line in out.splitlines():
        pid, etime, cmd = line.split(None, 2)
        days, _, hms = etime.rpartition("-")
        secs = sum(int(x) * 60 ** i for i, x in enumerate(reversed(hms.split(":")))) + int(days or 0) * 86400
        exe = re.search(r"([^\\/]+\.exe)\b", cmd, re.I)
        res.append((int(pid), (exe.group(1) if exe else cmd).lower(), secs))
    return res


def bottle_pids(name):
    """This bottle's processes: the Wine side by WINEPREFIX, then its Windows programs."""
    return sorted(set(wine_pids(name)) | set(exe_pids(name)))


def wine_pids(name):
    """Processes started with this bottle's WINEPREFIX, from ps -E (the environment, readable for your own). Mostly
    the wineserver: Windows programs overwrite their argv, which hides the environment from ps."""
    tag = f"WINEPREFIX={bottle(name)}"
    out = subprocess.run(["ps", "-axwwE", "-o", "pid=,command="], capture_output=True, text=True).stdout
    return [int(line.split(None, 1)[0]) for line in out.splitlines()
            if re.search(re.escape(tag) + r"(\s|$)", line) and int(line.split(None, 1)[0]) != os.getpid()]


def exe_pids(name):
    """Windows programs of this bottle: an .exe command whose working directory is inside it."""
    root = str(bottle(name)) + "/"
    out = subprocess.run(["lsof", "-w", "-d", "cwd", "-Fpn"], capture_output=True, text=True).stdout
    pids, pid = [], None
    for line in out.splitlines():
        if line[:1] == "p":
            pid = int(line[1:])
        elif line[:1] == "n" and line[1:].startswith(root):
            pids.append(pid)
    if not pids:
        return []
    out = subprocess.run(["ps", "-ww", "-o", "pid=,command=", "-p", ",".join(map(str, pids))],
                         capture_output=True, text=True).stdout
    return [int(l.split(None, 1)[0]) for l in out.splitlines() if ".exe" in l.lower()]


def steam_repair(name):
    """Mac Wine Launcher's Steam recovery: stop everything, clear the web views' cache, drop a steam.cfg that blocks
    Steam's self-update, start Steam and check its web helper comes up."""
    steam = steam_exe(name, "steam.exe") or sys.exit(f"Steam isn't installed in {name}")
    kill(name)
    for cache in [*bottle(name).glob("drive_c/users/*/AppData/Local/Steam/htmlcache"), steam.parent / "config/htmlcache"]:
        shutil.rmtree(cache, ignore_errors=True)
    if (cfgfile := steam.parent / "steam.cfg").exists():
        keep = [l for l in cfgfile.read_text(errors="replace").splitlines()
                if l.strip().lower() != "bootstrapperinhibitall=enable"]
        if any(l.strip() for l in keep):
            cfgfile.write_text("\n".join(keep) + "\n")
        else:
            cfgfile.rename(cfgfile.with_name("steam.cfg.disabled-by-windows-portal"))
    run(name, str(steam), wait=False)
    for _ in range(90):  # its first start after an update can take a while under Rosetta
        time.sleep(2)
        out = subprocess.run([wine(name), "tasklist"], env=env(name), capture_output=True, text=True).stdout
        if "steamwebhelper" in out.lower():
            return "Steam is up"
    return ("Steam's window didn't come up within 3 minutes. If it's still updating, give it time; "
            + ("on wine10, try: python3 portal.py sync " + name + " none" if engine(name) == "wine10" and sync_mode(name) != "none"
               else "otherwise run the repair again."))


def programs(name):
    """{display name: .lnk/.exe path}: the bottle's Start Menu plus programs added by hand."""
    p, users = bottle(name), bottle(name) / "drive_c/users"
    dirs = [p / "drive_c/ProgramData/Microsoft/Windows/Start Menu",
            *users.glob("*/AppData/Roaming/Microsoft/Windows/Start Menu"), *users.glob("*/Desktop")]
    # Wine symlinks Desktop to the Mac's ~/Desktop; skip it so we don't crawl the user's files.
    found = {l.stem: str(l) for d in dirs if d.is_dir() and not d.is_symlink()
             for l in sorted(d.rglob("*.lnk")) if "uninstall" not in l.stem.lower()}
    return {**found, **{t: p for t, p in library().get(name, {}).items() if os.path.exists(p)}}  # skip moved/deleted


def library():
    f = DATA / "library.json"
    return json.loads(f.read_text()) if f.exists() else {}


def save_library(lib):
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "library.json").write_text(json.dumps(lib, indent=1))


def add_program(name, path, title=None):
    """Adds a program that has no Start Menu shortcut (e.g. a portable game) to the library."""
    bottle(name)
    lib = library()
    lib.setdefault(name, {})[title or Path(path).stem] = str(Path(path).resolve())
    save_library(lib)


def remove_program(name, title):
    lib = library()
    lib.get(name, {}).pop(title, None)
    save_library(lib)


def catalog():
    c = dict(CATALOG)
    if (DATA / "catalog.json").exists():
        c.update(json.loads((DATA / "catalog.json").read_text()))
    return c


def download(url, file):
    # ponytail: cached forever, delete ~/Library/Caches/WindowsPortal to pick up newer installers.
    CACHE.mkdir(parents=True, exist_ok=True)
    dest = CACHE / Path(file).name
    if not dest.exists():
        part = dest.with_suffix(".part")
        have = part.stat().st_size if part.exists() else 0  # an interrupted download picks up where it stopped
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", **({"Range": f"bytes={have}-"} if have else {})})
        try:
            with urllib.request.urlopen(req) as r, open(part, "ab" if r.status == 206 else "wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)  # streamed, never the whole installer in memory
        except urllib.error.HTTPError as e:
            if e.code != 416:  # 416: the .part already holds the whole file
                raise
        part.rename(dest)
    return dest


def install(name, item):
    """Installs a catalog ITEM, or a local .exe/.msi/archive if ITEM is a path."""
    if os.path.exists(item):
        return install_file(name, item)
    e = catalog().get(item) or sys.exit(f"unknown item {item!r}; see: python3 portal.py catalog")
    if e.get("engine") and engine(name) == "gptk":  # modern launchers crash on GPTK's Wine 7.7; newer engines are fine
        sys.exit(f"{item} needs a newer engine than {name}'s {ENGINE_NAMES['gptk']}; use a Wine 10, Wine 11 or native bottle.")
    before = programs(name)
    if e.get("tricks"):
        tricks(name, "-q", *e["tricks"])
    if e.get("url"):
        run(name, str(download(e["url"], e.get("file") or "setup.exe")), *e.get("args", []))
    for url, file in e.get("urls", []):  # always the latest, so never from the cache
        (CACHE / file).unlink(missing_ok=True)
        rc = run(name, str(download(url, file)), *e.get("args", []))
        if rc not in (0, 1638 & 255, 3010 & 255):  # a newer one is installed; done, but wants a restart
            sys.exit(f"{file} failed with code {rc}")
    if item == "Steam" and engine(name) == "wine10" and "sync" not in cfg(name):
        sync_mode(name, "none")  # Steam's window hangs under msync/esync on this Wine
        print(f"{name}: sync set to none for Steam's window; python3 portal.py sync {name} msync trades that for game speed")
    if item == "Steam" and steam_exe(name, "steam.exe"):  # its installer starts Steam without the black-window fix
        kill(name)
        run(name, "steam.exe", wait=False)
    return register_new(name, before)


ARCHIVES = (".zip", ".7z", ".rar", ".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz", ".cab", ".iso")
NOT_MAIN = ("unins", "crash", "redist", "vc_redist", "dxsetup", "dotnet", "helper", "update", "report", "prereq", "anticheat")


def main_exe(folder):
    """Best guess at a folder's main program: shallowest, then biggest, .exe that isn't a helper."""
    folder = Path(folder)
    exes = sorted((p for p in folder.rglob("*.exe") if p.is_file() and not any(w in p.stem.lower() for w in NOT_MAIN)),
                  key=lambda p: (len(p.relative_to(folder).parts), -p.stat().st_size))
    return exes[0] if exes else None


def register_new(name, before, fallback=None, title=None):
    """Adds Mac apps for new Start Menu entries; with none, puts `fallback` (a portable exe) in the library."""
    added = {k: v for k, v in programs(name).items() if k not in before}
    if not added and fallback:
        title = title or Path(fallback).stem
        add_program(name, fallback, title)
        added = {title: str(Path(fallback).resolve())}
    for title, target in added.items():
        print("Mac app:", mac_app(name, target, title))
    return added


def install_file(name, path, title=None):
    """Runs an installer, or unpacks an archive into C:\\Games and installs/registers what's inside."""
    bottle(name)
    before, low = programs(name), path.lower()
    if low.endswith((".exe", ".msi", ".bat")):
        run(name, path)
        # ponytail: an exe that makes no shortcut is assumed portable; an installer that silently
        # skips shortcuts lands in the library as its setup.exe, Remove + Add Program fixes it.
        return register_new(name, before, fallback=None if low.endswith(".msi") else path, title=title)
    if not low.endswith(ARCHIVES):
        sys.exit(f"don't know how to install {Path(path).name}; use an .exe, .msi or archive")
    stem = Path(path).name
    for ext in ARCHIVES:
        stem = stem.removesuffix(ext).removesuffix(ext.upper())
    dest = bottle(name) / "drive_c/Games" / stem
    dest.mkdir(parents=True, exist_ok=True)
    # macOS tar is libarchive: zip, 7z, rar, cab, iso, tar.*; it refuses absolute and ../ paths.
    if subprocess.run(["tar", "-xf", path, "-C", str(dest)]).returncode:
        sys.exit(f"couldn't extract {Path(path).name}")
    exes = sorted((p for p in dest.rglob("*") if p.suffix.lower() in (".exe", ".msi") and p.is_file()),
                  key=lambda p: (len(p.relative_to(dest).parts), -p.stat().st_size))
    setup = next((p for p in exes if any(w in p.stem.lower() for w in ("setup", "install"))
                  and not any(w in p.stem.lower() for w in NOT_MAIN)), None)
    if setup and len(setup.relative_to(dest).parts) <= 2:
        run(name, str(setup))
        return register_new(name, before)
    main = main_exe(dest)
    if not main:
        sys.exit(f"no program found in {Path(path).name}; files are in {dest}")
    return register_new(name, before, fallback=str(main), title=title or stem)


STEAM_BOTTLE = "steam-gptk"  # GPTK bottle that Steam games get cloned into, for DirectX 12 / D3DMetal


def vdf_pairs(path):
    # ponytail: flat "key" "value" scan, enough for appmanifest/libraryfolders fields we read; not a real VDF parser.
    return re.findall(r'"([^"]*)"\s+"([^"]*)"', Path(path).read_text(errors="replace"))


def steam_games(name):
    """[(appid, title, game folder, last updated, bytes on disk)] for games Steam has fully installed in a bottle."""
    root = bottle(name) / "drive_c/Program Files (x86)/Steam/steamapps"
    libs = {root.resolve()}  # resolve: C: is reachable as both drive_c and dosdevices/c:
    if (root / "libraryfolders.vdf").exists():
        libs |= {(win_to_mac(name, v.replace("\\\\", "\\")) / "steamapps").resolve() for k, v in vdf_pairs(root / "libraryfolders.vdf") if k == "path"}
    games = []
    for lib in libs:
        for acf in lib.glob("appmanifest_*.acf"):
            d = {}
            for k, v in vdf_pairs(acf):
                d.setdefault(k, v)  # top-level keys come first; nested sections may reuse names
            if int(d.get("StateFlags", 0)) & 4 and not d.get("name", "").startswith(("Steamworks", "Steam Linux", "Proton")):
                games.append((d["appid"], d["name"], lib / "common" / d["installdir"], d.get("LastUpdated", ""),
                              int(d.get("SizeOnDisk") or 0)))
    return games


def uses_dx12(folder):
    """DirectX 12 games need GPTK's D3DMetal; everything else runs better on the newer Wine in Steam's own bottle."""
    import mmap
    folder = Path(folder)
    if any(folder.rglob("D3D12*.dll")) or any(folder.rglob("d3d12*.dll")):  # Agility SDK shipped with the game
        return True
    for exe in folder.rglob("*.exe"):
        try:
            with open(exe, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
                if m.find(b"d3d12.dll") != -1 or m.find(b"D3D12.dll") != -1:
                    return True
        except (OSError, ValueError):  # empty or unreadable file
            pass
    return False


def unplace_steam_game(entry):
    """Undoes sync_steam's library entry, Mac app and (for GPTK) clone of one game."""
    b, title = entry.get("bottle", STEAM_BOTTLE), entry["title"]
    if (HOME / b).is_dir():
        remove_program(b, title)
        prefix = f"WINEPREFIX={shlex.quote(str(HOME / b))} "
        for app in (APPS / f"{title.replace('/', '-')}.app", APPS / f"{title.replace('/', '-')} ({b}).app"):
            if (app / "Contents/MacOS/launch").exists() and prefix in (app / "Contents/MacOS/launch").read_text():
                shutil.rmtree(app)
        if b == STEAM_BOTTLE:
            shutil.rmtree(HOME / b / "drive_c/Games" / entry["dir"], ignore_errors=True)


_sync_lock = threading.Lock()  # the GUI refreshes from worker threads; two syncs must not clone over each other


def sync_steam():
    with _sync_lock:
        return _sync_steam()


def _sync_steam():
    """Puts every game Steam installs in the library, like CrossOver's game detection. DirectX 12 games get cloned
    into the GPTK bottle (APFS copy-on-write via cp -c: instant, no extra disk until Steam updates the original);
    the rest stay in Steam's bottle and launch through Steam, so they get their launch options and DRM."""
    sources = [b for b in bottles() if b != STEAM_BOTTLE and (bottle(b) / "drive_c/Program Files (x86)/Steam/steamapps").is_dir()]
    # keyed by bottle and app id: the same game can be installed in two bottles' Steams (e.g. Wine 11 and native)
    found = {f"{b}:{g[0]}": (b, *g) for b in sources for g in steam_games(b)}
    f = DATA / "steam_sync.json"
    synced = json.loads(f.read_text()) if f.exists() else {}
    # entries without "bottle" predate DX12-only cloning: redo them
    changed = {k: g for k, g in found.items() if synced.get(k, {}).get("stamp") != g[4] or "bottle" not in synced[k]}
    gone = [k for k in synced if k not in found]  # also old entries keyed by app id alone: redone below
    if not changed and not gone:
        return {}
    for key in gone:  # uninstalled in Steam
        unplace_steam_game(synced.pop(key))
    for key, (src, appid, title, folder, stamp, _) in changed.items():  # new or updated in Steam
        if key in synced:
            unplace_steam_game(synced[key])
        # D3DMetal is GPTK's: DirectX 12 needs it, and Highball's database names it best for some DX11 games too.
        # A wine10 bottle has D3DMetal itself, so its games stay with its Steam.
        if engine(src) not in ("wine10", "arm64") and (uses_dx12(folder) or (compat(appid).get("game") or {}).get("renderer") == "d3dmetal"):
            if not (HOME / STEAM_BOTTLE).exists():
                if not ENGINES["gptk"].exists():
                    sys.exit("DirectX 12 games need Game Porting Toolkit; run: python3 portal.py setup")
                new(STEAM_BOTTLE, "win10", "gptk")
            where, dest = STEAM_BOTTLE, bottle(STEAM_BOTTLE) / "drive_c/Games" / folder.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.rmtree(dest, ignore_errors=True)
            if os.stat(folder).st_dev == os.stat(dest.parent).st_dev:
                subprocess.run(["cp", "-cR", str(folder), str(dest)], check=True)
                exe = main_exe(dest)
                if exe:
                    (exe.parent / "steam_appid.txt").write_text(appid)  # lets SteamAPI_Init find its app id outside Steam
            else:  # another drive: cp -c can't clone across volumes, so GPTK runs it where Steam put it
                exe = main_exe(folder)
        else:
            where, exe = src, main_exe(folder)  # the exe only supplies the icon; launching goes through Steam
        if exe:
            add_program(where, str(exe), title)
            mac_app(where, str(exe), title)
        synced[key] = {"title": title, "dir": folder.name, "stamp": stamp, "bottle": where}
    f.write_text(json.dumps(synced, indent=1))
    return {"added or updated": [f"{found[k][2]} ({synced[k]['bottle']})" for k in changed], "removed": gone}


# Highball's open compatibility database (github.com/gauthierpiarrette/highball-db): per-game verdicts for Wine on
# Apple Silicon. Curated entries are CC0; "prediction" entries are ProtonDB-derived (ODbL), so they're labelled as such.
COMPAT_URL = "https://gethighball.com/data/steam/{}.json"
COMPAT_INDEX = "https://gethighball.com/data/games.json"
COMPAT_STATUS = {"verified-local": "Verified by Highball", "community": "Community reports say it runs",
                 "reported-upstream": "Reported working upstream", "blocked-anticheat": "Won't run: kernel anti-cheat",
                 "blocked-publisher": "Won't run: blocked by the publisher"}
RENDERERS = {"d3dmetal": "D3DMetal (the gptk engine)", "dxmt": "DXMT", "dxvk": "DXVK", "wined3d": "WineD3D",
             "vkd3d": "vkd3d-proton (DirectX 12)"}
# Bridgeplay's list (github.com/raymondchins/Bridgeplay, compat/games.json): games its maintainer ran on WineCX with
# Apple's D3DMetal, a second opinion that often covers new DirectX 12 games before Highball rates them.
BRIDGEPLAY_URL = "https://raw.githubusercontent.com/raymondchins/Bridgeplay/main/compat/games.json"
BRIDGEPLAY_PAGE = "https://bridgeplay.dev/compatibility"
BRIDGEPLAY_STATUS = {"platinum": "Runs perfectly", "gold": "Runs well", "silver": "Runs, minor issues",
                     "bronze": "Runs, with issues", "borked": "Won't run"}
REPORT_WORDS = {"smooth": "ran smoothly", "issues": "ran with issues", "failed": "didn't run"}
ISSUES_URL = "https://github.com/riceelijah/windows-portal/issues/new"


def compat_fetch(url, file, max_age=7 * 86400, cached_only=False):
    """JSON from url cached in CACHE/compat/file; None on 404, {} when offline with nothing cached."""
    out = CACHE / "compat" / file
    fresh = out.exists() and time.time() - out.stat().st_mtime < max_age
    if fresh or cached_only:
        return json.loads(out.read_text()) if out.exists() else {}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "WindowsPortal"}), timeout=10) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code != 404:
            return json.loads(out.read_text()) if out.exists() else {}
        data = None  # nothing known about it: cache that too
    except (OSError, ValueError):  # offline or garbled: a stale answer beats none
        return json.loads(out.read_text()) if out.exists() else {}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data))
    return data


def bridgeplay(appid, cached_only=False):
    """Bridgeplay's tested entry for a Steam app id, or None (its untested entries count as none)."""
    games = compat_fetch(BRIDGEPLAY_URL, "bridgeplay.json", max_age=86400, cached_only=cached_only)
    hit = next((g for g in games if str(g.get("appid")) == str(int(appid))), None) if isinstance(games, list) else None
    return hit if hit and hit.get("status") in BRIDGEPLAY_STATUS else None


def compat(appid, cached_only=False):
    """What's known about a Steam app id: Highball's {"game": {...}} curated or {"prediction": {...}} odds, with
    {"bridgeplay": {...}} when Bridgeplay tested it; {} if nothing."""
    d = compat_fetch(COMPAT_URL.format(int(appid)), f"{int(appid)}.json", cached_only=cached_only) or {}
    if bp := bridgeplay(appid, cached_only):
        d = {**d, "bridgeplay": bp}
    return d


def compat_url(d):
    return d.get("url") or (BRIDGEPLAY_PAGE if d.get("bridgeplay") else "https://gethighball.com/database/")


def bridgeplay_verdict(bp):
    s = BRIDGEPLAY_STATUS.get(bp["status"], bp["status"])
    if bp["status"] == "borked":
        return f"{s}: {bp['notes']} (Bridgeplay's test)" if bp.get("notes") else f"{s} (Bridgeplay's test)"
    on = f" on {RENDERERS.get(bp['backend'], bp['backend']).split(' (')[0]}" if bp.get("backend") else ""
    return f"{s}{on} (Bridgeplay's test)"


def compat_verdict(d):
    """One line for the library, e.g. 'Community reports say it runs · best on DXVK'; None if unknown."""
    if g := d.get("game"):
        line = COMPAT_STATUS.get(g.get("status"), g.get("status") or "Unknown")
        return line + (f" · best on {RENDERERS.get(g['renderer'], g['renderer'])}" if g.get("renderer") else "")
    if bp := d.get("bridgeplay"):  # a run on a Mac beats odds from Linux reports
        return bridgeplay_verdict(bp)
    if d.get("prediction"):
        return f"{d.get('label', d['prediction'].get('macPrediction'))} (prediction from Linux reports, ODbL)"
    return None


def compat_blocked(d):
    return (d.get("game") or {}).get("status", "").startswith("blocked") or \
        (not d.get("game") and (d.get("bridgeplay") or {}).get("status") == "borked")


def reports():
    f = DATA / "reports.json"
    return json.loads(f.read_text()) if f.exists() else {}


def report_key(name, target):
    return appid_for(name, target) or program_exe(name, target).lower()


def report(name, target, verdict, note="", title=None):
    """Remembers how a game ran (smooth, issues or failed) and what it ran on, like Bridgeplay's one-tap report when
    a game closes. It stays on this Mac; Report… in the library (or report-url) drafts a GitHub issue from it."""
    if verdict not in REPORT_WORDS:
        sys.exit(f"report: {', '.join(REPORT_WORDS)}")
    try:
        chip = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip()
    except OSError:
        chip = ""
    r = reports()
    r[report_key(name, target)] = {"title": title or Path(str(target)).stem, "verdict": verdict, "note": note,
                                   "bottle": name, "engine": engine(name), "graphics": game_layer(name, target),
                                   "when": time.strftime("%Y-%m-%d"), "macos": platform.mac_ver()[0] or platform.platform(),
                                   "chip": chip or platform.machine()}
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "reports.json").write_text(json.dumps(r, indent=1))
    return r[report_key(name, target)]


def report_text():
    r = reports()
    return "\n".join(f"{v['when']}\t{v['title']}\t{REPORT_WORDS.get(v['verdict'], v['verdict'])}\t{v['engine']}/{v['graphics']}"
                     + (f"\t{v['note']}" if v.get("note") else "") for v in r.values()) or \
        "No reports yet. Play a game and answer “How did it run?” when it closes, or: python3 portal.py report NAME PROGRAM smooth|issues|failed"


def report_url(name, target):
    """A GitHub issue for this project's game-report form, prefilled from the game's report."""
    r = reports().get(report_key(name, target)) or {}
    appid, title = appid_for(name, target), r.get("title") or Path(str(target)).stem
    fields = {"template": "game-report.yml", "title": f"Game report: {title}",
              "game": f"{title} (Steam {appid})" if appid else title,
              "verdict": {"smooth": "Smooth", "issues": "Has issues", "failed": "Didn't run"}.get(r.get("verdict"), ""),
              "setup": f"{ENGINE_NAMES[engine(name)]} · graphics {r.get('graphics') or game_layer(name, target)} · "
                       f"macOS {r.get('macos') or platform.mac_ver()[0]} · {r.get('chip', '')}".rstrip(" ·"),
              "notes": r.get("note", "")}
    return ISSUES_URL + "?" + urllib.parse.urlencode({k: v for k, v in fields.items() if v})


def compat_report(game):
    """Text report for `compat`: a Steam app id, or a title looked up in installed Steam games, then the database."""
    if not str(game).isdigit():
        q = game.lower()
        installed = {t: a for b in bottles() if (bottle(b) / "drive_c/Program Files (x86)/Steam/steamapps").is_dir()
                     for a, t, *_ in steam_games(b)}
        index = (compat_fetch(COMPAT_INDEX, "games.json", max_age=86400) or {}).get("games", [])
        hits = [(t, a) for t, a in installed.items() if q in t.lower()] + \
               [(g["title"], g["steam_appid"]) for g in index if q in g["title"].lower() and g.get("steam_appid")]
        if not hits:
            return f"{game!r} isn't in Highball's database. Try its Steam app id (the number in its store URL)."
        exact = [h for h in hits if h[0].lower() == q]
        if len({a for _, a in hits}) > 1 and not exact:
            return "Which one?\n" + "\n".join(f"  {a}\t{t}" for t, a in dict.fromkeys(hits))
        game = (exact or hits)[0][1]
    d, fix = compat(game), gamefix(game)
    if not d and not fix:
        return f"No data for Steam app {game} (or offline). Browse https://gethighball.com/database/ and {BRIDGEPLAY_PAGE}"
    g = d.get("game") or d.get("prediction") or {}
    title = g.get("title") or (d.get("bridgeplay") or {}).get("name") or fix.get("title") or game
    lines = [f"{title} (Steam {game}): {compat_verdict(d) or 'not in the compatibility databases'}"]
    if d.get("game"):
        lines += [f"  {g['notes']}"] if g.get("notes") else []
        lines += [f"  Known issue: {i['symptom']}\n    Fix: {i['fix']}" for i in g.get("knownIssues") or []]
        if g.get("anticheat"):
            lines.append(f"  Anti-cheat: {', '.join(g['anticheat'].get('names', []))}")
    elif d.get("prediction"):
        lines.append(f"  {d.get('note', '')} ProtonDB tier: {g.get('protonTier')}.")
    if bp := d.get("bridgeplay"):
        where = ", ".join(x for x in (bp.get("engine"), bp.get("tested_on"), bp.get("last_tested")) if x)
        lines.append(f"  Bridgeplay: {bp['status']} on {bp.get('backend') or 'its engine'}" + (f" ({where})" if where else "")
                     + (f": {bp['notes']}" if bp.get("notes") else ""))
        if bp.get("anticheat") and bp["anticheat"] != "none known":
            lines.append(f"  Anti-cheat: {bp['anticheat']}")
    if fix.get("warn"):
        lines.append(f"  Not expected to run: {fix['warn']}")
    if describe_fix(fix):
        lines.append(f"  Built-in fix: {describe_fix(fix)} ({fix.get('source', 'see GAMEFIXES')})")
    if d.get("game") or d.get("prediction"):
        lines.append(f"  {d.get('url', 'https://gethighball.com/database/')}  (data: {d.get('license')}, highball-db)")
    if d.get("bridgeplay"):
        lines.append(f"  {BRIDGEPLAY_PAGE}  (Bridgeplay's tests, GPL-3.0)")
    return "\n".join(lines)


def steam_appid_of(name, title):
    """Steam app id of a library entry steam_sync placed, else None."""
    f = DATA / "steam_sync.json"
    synced = json.loads(f.read_text()) if f.exists() else {}
    return next((k.split(":")[-1] for k, e in synced.items() if e["title"] == title and e.get("bottle", STEAM_BOTTLE) == name), None)

# ---------- game stores: everything you own on Steam, Epic, GOG and itch.io, installed or not ----------
STORES = {"steam": "Steam", "epic": "Epic Games", "gog": "GOG", "itch": "itch.io", "amazon": "Amazon Games"}
STORE_DIR = DATA / "stores"  # tokens and cached library lists; readable by this user only
LEGENDARY_HOME = DATA / "legendary"
# GOG Galaxy's own public client credentials, which every third-party GOG client (Heroic, lgogdownloader, minigalaxy) uses.
GOG_CLIENT = ("46899977096215655", "9d85c43b1482497dbbce61f6e4aa173a433796eeae2ca8c5f6129f2dc4de46d9")
GOG_REDIRECT = "https://embed.gog.com/on_login_success?origin=client"
STORE_LOGIN = {
    "epic": ("https://legendary.gl/epiclogin", "Sign in to Epic, then copy the authorizationCode value shown (without quotes)."),
    "gog": ("https://auth.gog.com/auth?" + urllib.parse.urlencode({"client_id": GOG_CLIENT[0], "redirect_uri": GOG_REDIRECT,
                                                                   "response_type": "code", "layout": "client2"}),
            "Sign in to GOG. You land on a blank page: copy its whole address."),
    "itch": ("https://itch.io/user/settings/api-keys", "Click \"Generate new API key\" and copy the key."),
    "amazon": (None, "Sign in to Amazon. You land on amazon.com: copy that page's whole address."),  # Nile makes the URL
}


def store_file(file, data=None):
    f = STORE_DIR / file
    if data is None:
        return json.loads(f.read_text()) if f.exists() else {}
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    f.touch(0o600)
    f.write_text(json.dumps(data, indent=1))
    return data


def http_json(url, headers=None, data=None):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": "WindowsPortal", **(headers or {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def fetch_authed(url, auth, folder, name=None):
    """Downloads url to folder (the file's own name unless given), sending auth only to url itself, never the CDN
    it redirects to. Kept in the cache, so a repeated install doesn't download again."""
    req = urllib.request.Request(url, headers={"User-Agent": "WindowsPortal"})
    for k, v in auth.items():
        req.add_unredirected_header(k, v)
    with urllib.request.urlopen(req) as r:
        dest = Path(folder) / (name or urllib.parse.unquote(Path(urllib.parse.urlparse(r.url).path).name))
        size = int(r.headers.get("Content-Length") or -1)
        if not (dest.exists() and dest.stat().st_size == size):
            dest.parent.mkdir(parents=True, exist_ok=True)
            with open(dest.with_suffix(dest.suffix + ".part"), "wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
            dest.with_suffix(dest.suffix + ".part").rename(dest)
    return dest


def store_connected(store):
    return {"steam": lambda: True, "epic": lambda: (LEGENDARY_HOME / "user.json").exists(),
            "gog": lambda: bool(store_file("gog.json")), "itch": lambda: bool(store_file("itch.json")),
            "amazon": lambda: (NILE_HOME / "current_user.json").exists()}[store]()


def store_login_start(store):
    """Opens the store's sign-in page; returns what to paste back."""
    if store not in STORE_LOGIN:
        sys.exit("store login: epic, gog, itch or amazon (Steam needs no login here: sign in to Steam in a bottle)")
    url = STORE_LOGIN[store][0]
    if store == "amazon":  # Nile makes a one-time device login; keep its half until the address comes back
        url = store_file("amazon-pending.json", nile_json("auth", "--login", "--non-interactive"))["url"]
    subprocess.run(["open", url])
    return STORE_LOGIN[store][1]


def store_login(store, code=None):
    """Connects an account. Without code, opens the sign-in page and says what to paste back."""
    if not code:
        return f"{store_login_start(store)}\nThen run: python3 portal.py store login {store} PASTED"
    code = code.strip().strip('"')
    if store == "amazon":
        q = urllib.parse.parse_qs(urllib.parse.urlparse(code).query)
        pending = store_file("amazon-pending.json") or sys.exit("start again: python3 portal.py store login amazon")
        nile("register", "--code", q.get("openid.oa2.authorization_code", [code])[0], "--client-id", pending["client_id"],
             "--code-verifier", pending["code_verifier"], "--serial", pending["serial"])
        (STORE_DIR / "amazon-pending.json").unlink(missing_ok=True)
    elif store == "epic":
        legendary("auth", "--disable-webview", "--code", code)
    elif store == "gog":
        code = urllib.parse.parse_qs(urllib.parse.urlparse(code).query).get("code", [code])[0]  # the address or the code
        gog_token(grant_type="authorization_code", code=code, redirect_uri=GOG_REDIRECT)
    else:
        try:
            http_json("https://api.itch.io/profile", {"Authorization": f"Bearer {code}"})
        except urllib.error.HTTPError:
            sys.exit("itch.io didn't accept that API key")
        store_file("itch.json", {"key": code})
    store_list(store)
    return f"connected {STORES[store]}"


def store_logout(store):
    if store == "epic" and store_connected("epic"):
        legendary("auth", "--delete")
    if store == "amazon" and store_connected("amazon"):
        nile("auth", "--logout")
    for f in (f"{store}.json", f"{store}-library.json"):
        (STORE_DIR / f).unlink(missing_ok=True)


def store_list(store, refresh=True):
    """{id: {"title", "installed": bottle or None, ...}} of everything the account owns; cached for offline use."""
    if store == "steam":  # read from disk, so always fresh
        games, on_mac = {}, mac_steam_installed()
        for b in bottles():
            installed = {g[0]: g[4] for g in steam_games(b)} if (steam_root(b) / "steamapps").is_dir() else {}
            for appid, g in steam_owned(b).items():
                if appid not in games or appid in installed:  # owned in several bottles: the one it's installed in
                    games[appid] = {**g, "bottle": b, "installed": b if appid in installed else None,
                                    "mac_installed": appid in on_mac, "size": installed.get(appid) or g["size"]}
        return games
    if not refresh or not store_connected(store):
        return store_file(f"{store}-library.json")
    games = {"epic": epic_list, "gog": gog_list, "itch": itch_list, "amazon": amazon_list}[store]()
    records = store_file("installed.json")
    for gid, g in games.items():
        r = records.get(f"{store}:{gid}")
        g.setdefault("installed", r["bottle"] if r and (HOME / r["bottle"]).is_dir() else None)
    return store_file(f"{store}-library.json", games)


def store_install(store, gid, name):
    bottle(name)
    gid = str(gid)
    if store == "steam":  # Steam itself downloads it, in its window
        if not (steam := steam_exe(name, "steam.exe")):
            sys.exit(f"Steam isn't installed in {name}")
        return run(name, str(steam), f"steam://install/{gid}", wait=False)
    before = programs(name)
    title = (store_list(store, refresh=False).get(gid) or {}).get("title")
    path = {"epic": epic_install, "gog": gog_install, "itch": itch_install, "amazon": amazon_install}[store](name, gid)
    added = register_new(name, before) if store in ("epic", "amazon") else install_file(name, str(path), title)
    target = next(iter(added.values()), None)
    store_file("installed.json", {**store_file("installed.json"),
                                  f"{store}:{gid}": {"bottle": name, "title": title, "target": target}})
    games = store_list(store, refresh=False)
    if gid in games:
        games[gid]["installed"] = name
        store_file(f"{store}-library.json", games)
    return added


MAC_GAMES = Path.home() / "Games"  # where Mac versions Windows Portal installs itself go (Epic)


def store_mac(store, gid):
    """Gets or plays the game's native Mac version through that store's own Mac route. Returns a message."""
    gid = str(gid)
    g = store_list(store, refresh=False).get(gid) or sys.exit(f"unknown {store} game {gid}")
    if not g.get("mac"):
        sys.exit(f"{g['title']} has no Mac version on {STORES[store]}")
    if store == "steam":
        if g.get("mac_installed"):
            subprocess.run(["open", f"steam://rungameid/{gid}"])
            return f"Starting {g['title']} in Steam for Mac"
        if mac_steam_app():
            subprocess.run(["open", f"steam://install/{gid}"])
            return f"Steam for Mac is installing {g['title']}"
        subprocess.run(["open", "https://store.steampowered.com/about/"])
        return "Install Steam for Mac from the page that just opened, sign in, then choose Get Mac Version again"
    if store == "epic":
        if g.get("mac_installed"):
            legendary("launch", gid, "--skip-version-check")
            return f"Starting {g['title']}"
        (MAC_GAMES / "Epic").mkdir(parents=True, exist_ok=True)
        legendary("install", gid, "--platform", "Mac", "--base-path", str(MAC_GAMES / "Epic"), "-y", "--skip-sdl", stream=True)
        games = store_list("epic", refresh=False)
        games.setdefault(gid, g)["mac_installed"] = True
        store_file("epic-library.json", games)
        return f"Installed the Mac version of {g['title']} in {MAC_GAMES / 'Epic'}"
    if store == "gog":
        d = http_json(f"https://embed.gog.com/account/gameDetails/{gid}.json", gog_auth())
        langs = {lang: files for lang, files in d.get("downloads", [])}
        files = (langs.get("English") or next(iter(langs.values()), {})).get("mac")
        if not files:
            sys.exit("GOG has no Mac installer for this game")
        parts = [fetch_authed(f"https://embed.gog.com{f['manualUrl']}", gog_auth(), CACHE / "gog-mac" / gid) for f in files]
        pkg = next((p for p in parts if p.suffix.lower() in (".pkg", ".dmg")), parts[0])
        subprocess.run(["open", str(pkg)])  # macOS's own Installer (or the disk image) takes it from here
        return f"Opened the Mac installer for {g['title']}"
    if store == "itch":
        subprocess.run(["open", g.get("url") or f"https://itch.io/search?q={urllib.parse.quote(g['title'])}"])
        return f"Opened {g['title']} on itch.io; download the macOS build there"
    sys.exit(f"{STORES[store]} has no Mac versions")


def store_play(store, gid):
    gid = str(gid)
    g = store_list(store, refresh=False).get(gid) or {}
    if store == "steam":
        if not g.get("installed"):
            sys.exit("not installed; install it first")
        return run(g["installed"], str(steam_exe(g["installed"], "steam.exe")), "-applaunch", gid, wait=False)
    r = store_file("installed.json").get(f"{store}:{gid}") or sys.exit("not installed by Windows Portal; install it first")
    if store in ("epic", "amazon"):
        return (epic_launch if store == "epic" else amazon_launch)(r["bottle"], gid)
    if not r.get("target"):
        sys.exit(f"don't know which program starts it; use Add Program in bottle {r['bottle']}")
    return run(r["bottle"], r["target"], wait=False)


# Steam: the library the Windows Steam client already keeps on disk after one sign-in. No password or API key.
def steam_root(name):
    return bottle(name) / "drive_c/Program Files (x86)/Steam"


def steam_owned(name):
    """{appid: {"title", "mac", "size"}} of games the account signed in to a bottle's Steam owns: appcache/librarycache
    has a folder (older clients: files) per owned app, and appinfo.vdf says which are games, their OSes and sizes."""
    cache = steam_root(name) / "appcache/librarycache"
    ids = {int(m.group()) for p in cache.iterdir() if (m := re.match(r"\d+", p.name))} if cache.is_dir() else set()
    info = steam_appinfo(steam_root(name) / "appcache/appinfo.vdf", ids) if ids else {}
    return {str(a): {"title": t, "mac": "macos" in oslist, "size": size}
            for a, (t, kind, oslist, size) in sorted(info.items(), key=lambda i: str(i[1][0]).lower()) if kind == "game" and t}


MAC_STEAM = Path.home() / "Library/Application Support/Steam"  # the native Mac Steam client's data


def mac_steam_app():
    return next((p for p in (Path("/Applications/Steam.app"), Path.home() / "Applications/Steam.app") if p.exists()), None)


def mac_steam_installed():
    """App ids the native Mac Steam client has fully installed, in any of its library folders."""
    root = MAC_STEAM / "steamapps"
    libs = {root} | ({Path(v) / "steamapps" for k, v in vdf_pairs(root / "libraryfolders.vdf") if k == "path"}
                     if (root / "libraryfolders.vdf").exists() else set())
    out = set()
    for lib in libs:
        for acf in lib.glob("appmanifest_*.acf"):
            d = {}
            for k, v in vdf_pairs(acf):
                d.setdefault(k, v)
            if int(d.get("StateFlags", 0)) & 4:
                out.add(d.get("appid"))
    return out


def steam_appinfo(path, wanted):
    """{appid: (name, type, oslist, size)} from Steam's binary appinfo.vdf (formats 28 and 29), for the appids in
    wanted. size: about how much installs, from the Windows depots in the default language (Steam may skip some)."""
    try:
        b = Path(path).read_bytes()
    except OSError:
        return {}
    if len(b) < 16 or struct.unpack_from("<I", b, 0)[0] not in (0x07564428, 0x07564429):
        return {}
    try:
        return _appinfo(b, wanted)
    except (ValueError, IndexError, struct.error):
        return {}  # mid-write or a format Steam hasn't told anyone about: no library rather than a crash


def _appinfo(b, wanted):
    magic, = struct.unpack_from("<I", b, 0)
    strings, off = None, 8
    if magic == 0x07564429:  # keys are indexes into a string table at the end of the file
        table, = struct.unpack_from("<q", b, off)
        off += 8
        count, = struct.unpack_from("<I", b, table)
        strings, p = [], table + 4
        for _ in range(count):
            end = b.index(b"\0", p)
            strings.append(b[p:end].decode("utf-8", "replace"))
            p = end + 1

    def cstr(o):
        end = b.index(b"\0", o)
        return b[o:end].decode("utf-8", "replace"), end + 1

    def obj(o):  # binary KeyValues: type byte, key, value; 0x08 closes the object
        out = {}
        while (t := b[o]) != 8:
            o += 1
            if strings is None:
                key, o = cstr(o)
            else:
                key, o = strings[struct.unpack_from("<I", b, o)[0]], o + 4
            if t == 0:
                out[key.lower()], o = obj(o)
            elif t == 1:
                out[key.lower()], o = cstr(o)
            elif t in (2, 3, 4, 6):
                out[key.lower()], o = struct.unpack_from("<i", b, o)[0], o + 4
            elif t in (7, 10):
                out[key.lower()], o = struct.unpack_from("<q", b, o)[0], o + 8
            else:
                raise ValueError(f"value type {t}")
        return out, o + 1

    apps = {}
    while (appid := struct.unpack_from("<I", b, off)[0]):
        size, = struct.unpack_from("<I", b, off + 4)
        start, off = off + 8, off + 8 + size
        if appid in wanted:
            try:  # skip state, update time, token, hashes and change number (60 bytes) to the KeyValues
                root, _ = obj(start + 60)
                ai = root.get("appinfo", root)
                common = ai.get("common", {})
                oslist = str(common.get("oslist", "")).lower()
                mac_exes = [str(v.get("executable", "")) for v in ((ai.get("config") or {}).get("launch") or {}).values()
                            if isinstance(v, dict) and "macos" in str((v.get("config") or {}).get("oslist", ""))]
                # ponytail: Valve's old Source games (Portal, Half-Life 2...) still list macos but only ship a 32-bit
                # build, started by a .sh script, that no macOS since Catalina runs; anything else listed is trusted.
                if mac_exes and all(e.endswith(".sh") for e in mac_exes) and str(common.get("osarch", "")) != "64":
                    oslist = oslist.replace("macos", "")
                size = sum(int(((d.get("manifests") or {}).get("public") or {}).get("size", 0) or 0)
                           for k, d in (ai.get("depots") or {}).items() if k.isdigit() and isinstance(d, dict)
                           and "windows" in str((d.get("config") or {}).get("oslist", "windows"))
                           and str((d.get("config") or {}).get("language", "")) in ("", "english")
                           and not d.get("dlcappid") and not {"optionaldlc", "lowviolence"} & set(d.get("config") or {}))
                apps[appid] = (common.get("name"), str(common.get("type", "")).lower(), oslist, size)
            except (ValueError, IndexError, struct.error, AttributeError):
                pass  # one odd entry shouldn't hide the rest of the library
    return apps


# Epic: through Legendary (github.com/legendary-gl/legendary), which installs and launches Epic games without the Epic
# launcher, whose installs fail under Wine. Your login stays in LEGENDARY_HOME.
def legendary(*args, stream=False):
    exe = DATA / "tools/legendary"
    if not exe.exists():
        if platform.machine() != "arm64":  # the pinned build is Apple Silicon only
            exe = Path(shutil.which("legendary") or sys.exit("Epic needs Legendary on Intel Macs: pip3 install legendary-gl"))
        else:
            exe.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(fetch("legendary"), exe)
            exe.chmod(0o755)
    e = {**os.environ, "LEGENDARY_CONFIG_PATH": str(LEGENDARY_HOME)}
    if stream:  # installs: show progress
        if rc := subprocess.run([str(exe), *args], env=e).returncode:
            sys.exit(f"legendary {args[0]} failed ({rc})")
        return ""
    p = subprocess.run([str(exe), *args], env=e, capture_output=True, text=True)
    if p.returncode:
        sys.exit(f"legendary {args[0]} failed: {(p.stderr or p.stdout).strip().splitlines()[-1:] or p.returncode}")
    return p.stdout


def legendary_json(*args):
    out = legendary(*args)
    starts = [i for i in (out.find("["), out.find("{")) if i >= 0]
    return json.loads(out[min(starts):]) if starts else None


def epic_installed():
    """{app_name: (install folder, executable)} for games Legendary installed whose folder still exists."""
    return {g["app_name"]: (g["install_path"], g.get("executable", "")) for g in legendary_json("list-installed", "--json") or []
            if g.get("install_path") and os.path.isdir(g["install_path"])}


def epic_list():
    where = {app: next((b for b in bottles() if str(Path(path).resolve()).startswith(f"{(HOME / b / 'drive_c').resolve()}/")), None)
             for app, (path, _) in epic_installed().items()}
    mac = {g["app_name"] for g in legendary_json("list", "--platform", "Mac", "--json") or []}
    mac_done = {app for app, (path, _) in epic_installed().items() if not where.get(app)}  # installed outside any bottle
    return {g["app_name"]: {"title": g.get("app_title") or g["app_name"], "installed": where.get(g["app_name"]),
                            "mac": g["app_name"] in mac, "mac_installed": g["app_name"] in mac_done,
                            "cover": next((i["url"] for i in (g.get("metadata") or {}).get("keyImages", [])
                                           if i.get("type") == "DieselGameBoxTall"), None)}
            for g in legendary_json("list", "--platform", "Windows", "--json") or []}


def epic_install(name, app):
    base = bottle(name) / "drive_c/Games"
    base.mkdir(parents=True, exist_ok=True)
    # -y answers the confirmations and --skip-sdl the optional-content prompt, which would otherwise wait on stdin
    legendary("install", app, "--platform", "Windows", "--base-path", str(base), "-y", "--skip-sdl", stream=True)
    path, exe = epic_installed().get(app) or sys.exit(f"Legendary didn't install {app}")
    title = (store_list("epic", refresh=False).get(app) or {}).get("title") or app
    target = str(Path(path) / exe.replace("\\", "/"))
    store_file("installed.json", {**store_file("installed.json"), f"epic:{app}": {"bottle": name, "title": title, "target": target}})
    add_program(name, target, title)
    return None


def launcher_app_of(name, target):
    """(store, id) if target is an Epic or Amazon game Windows Portal installed in this bottle: those start through
    their store's tool, for a login token (Epic) or the store's variables (Amazon)."""
    if not (STORE_DIR / "installed.json").exists():
        return None
    return next((tuple(k.split(":", 1)) for k, r in store_file("installed.json").items()
                 if k.split(":", 1)[0] in ("epic", "amazon") and r["bottle"] == name and r.get("target") == target), None)


def epic_launch(name, app, *extra):
    """Starts an Epic game with the one-time login token Legendary fetches; most Epic games refuse to start without it."""
    info = legendary_json("launch", app, "--json", "--skip-version-check", "--no-wine")  # --no-wine: we run Wine ourselves
    folder = Path(info["game_directory"])
    exe = folder / info["game_executable"].replace("\\", "/")
    args = [*info.get("egl_parameters", []), *info.get("game_parameters", []), *info.get("user_parameters", []), *extra]
    return subprocess.Popen([wine(name), str(exe), *args], env={**env(name, str(exe)), **(info.get("environment") or {})},
                            cwd=info.get("working_directory") or folder)


# GOG: your library and its offline installers, through GOG's own web API.
def gog_token(**params):
    t = http_json("https://auth.gog.com/token?" + urllib.parse.urlencode(
        {"client_id": GOG_CLIENT[0], "client_secret": GOG_CLIENT[1], **params}))
    t["expires_at"] = time.time() + t.get("expires_in", 3600) - 60
    return store_file("gog.json", t)


def gog_auth():
    t = store_file("gog.json") or sys.exit("connect GOG first: python3 portal.py store login gog")
    if time.time() > t["expires_at"]:
        t = gog_token(grant_type="refresh_token", refresh_token=t["refresh_token"])
    return {"Authorization": f"Bearer {t['access_token']}"}


def gog_list():
    games, page, pages = {}, 1, 1
    while page <= pages:
        d = http_json(f"https://embed.gog.com/account/getFilteredProducts?mediaType=1&page={page}", gog_auth())
        pages, page = d.get("totalPages", 1), page + 1
        for g in d.get("products", []):
            games[str(g["id"])] = {"title": g.get("title", g["id"]), "windows": (g.get("worksOn") or {}).get("Windows", True),
                                   "mac": bool((g.get("worksOn") or {}).get("Mac"))}
    return games


def gog_install(name, gid):
    """Downloads a game's Windows installer (every part of it) and returns the .exe to run."""
    d = http_json(f"https://embed.gog.com/account/gameDetails/{gid}.json", gog_auth())
    langs = {lang: files for lang, files in d.get("downloads", [])}  # [["English", {"windows": [...], "mac": [...]}], ...]
    files = (langs.get("English") or next(iter(langs.values()), {})).get("windows")
    if not files:
        sys.exit("GOG has no Windows installer for this game")
    parts = [fetch_authed(f"https://embed.gog.com{f['manualUrl']}", gog_auth(), CACHE / "gog" / gid) for f in files]
    return next(p for p in parts if p.suffix.lower() == ".exe")  # setup_*.exe; its .bin parts sit beside it


# itch.io: owned and claimed games, with a personal API key.
def itch_auth():
    k = store_file("itch.json").get("key") or sys.exit("connect itch.io first: python3 portal.py store login itch")
    return {"Authorization": f"Bearer {k}"}


def itch_windows(o):  # the API has said "windows" three ways over the years
    return bool(o.get("p_windows") or "p_windows" in (o.get("traits") or []) or (o.get("platforms") or {}).get("windows"))


def itch_mac(o):
    return bool(o.get("p_osx") or "p_osx" in (o.get("traits") or []) or (o.get("platforms") or {}).get("osx"))


def itch_list():
    games = {}
    for page in range(1, 200):
        keys = http_json(f"https://api.itch.io/profile/owned-keys?page={page}", itch_auth()).get("owned_keys") or []
        if not keys:
            break
        for k in keys:
            g = k.get("game") or {}
            games[str(k["id"])] = {"title": g.get("title", "?"), "game_id": k.get("game_id", g.get("id")), "windows": itch_windows(g),
                                   "mac": itch_mac(g), "url": g.get("url"), "cover": g.get("cover_url")}
    return games


def itch_install(name, kid):
    g = store_list("itch", refresh=False).get(kid) or sys.exit("unknown itch.io game; run: python3 portal.py store list itch")
    ups = http_json(f"https://api.itch.io/games/{g['game_id']}/uploads?download_key_id={kid}", itch_auth()).get("uploads", [])
    win = [u for u in ups if itch_windows(u) and not u.get("demo") and "demo" not in (u.get("traits") or [])]
    if not win:
        sys.exit("this game has no Windows download on itch.io")
    u = win[0]  # the developer's first Windows upload is the main one
    return fetch_authed(f"https://api.itch.io/uploads/{u['id']}/download?download_key_id={kid}", itch_auth(),
                        CACHE / "itch" / kid, u.get("filename"))


# Amazon Games (Prime Gaming): through Nile (github.com/imLinguin/nile), Heroic's Amazon client. Login stays in NILE_HOME.
NILE_HOME = DATA / "nile"


def nile(*args, stream=False):
    exe = DATA / "tools/nile"
    if not exe.exists():
        if platform.machine() != "arm64":
            exe = Path(shutil.which("nile") or sys.exit("Amazon Games needs Nile on Intel Macs: pip3 install git+https://github.com/imLinguin/nile"))
        else:
            exe.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(fetch("nile"), exe)
            exe.chmod(0o755)
    e = {**os.environ, "NILE_CONFIG_PATH": str(DATA)}  # Nile adds its own "nile" folder: NILE_HOME
    if stream:
        if rc := subprocess.run([str(exe), *args], env=e).returncode:
            sys.exit(f"nile {args[0]} failed ({rc})")
        return ""
    p = subprocess.run([str(exe), *args], env=e, capture_output=True, text=True)
    if p.returncode:
        sys.exit(f"nile {args[0]} failed: {(p.stderr or p.stdout).strip().splitlines()[-1:] or p.returncode}")
    return p.stdout


def nile_json(*args):
    out = nile(*args)
    starts = [i for i in (out.find("["), out.find("{")) if i >= 0]
    return json.loads(out[min(starts):]) if starts else None


def nile_file(name):
    f = NILE_HOME / f"{name}.json"
    return json.loads(f.read_text()) if f.exists() else []


def amazon_list():
    nile("library", "sync")
    installed = {g["id"]: g["path"] for g in nile_file("installed") if os.path.isdir(g.get("path", ""))}
    where = {gid: next((b for b in bottles() if str(Path(path).resolve()).startswith(f"{(HOME / b / 'drive_c').resolve()}/")), None)
             for gid, path in installed.items()}
    return {g["product"]["id"]: {"title": g["product"].get("title") or g["product"]["id"], "installed": where.get(g["product"]["id"]),
                                 "cover": (g["product"].get("productDetail") or {}).get("iconUrl")}
            for g in nile_file("library") if g.get("product", {}).get("id")}


def amazon_install(name, gid):
    base = bottle(name) / "drive_c/Games"
    base.mkdir(parents=True, exist_ok=True)
    nile("install", gid, "--base-path", str(base), stream=True)
    path = next((g["path"] for g in nile_file("installed") if g["id"] == gid), None) or sys.exit(f"Nile didn't install {gid}")
    fuel = json.loads((Path(path) / "fuel.json").read_text()) if (Path(path) / "fuel.json").exists() else {}
    cmd = (fuel.get("Main") or {}).get("Command")
    target = str(Path(path) / cmd.replace("\\", "/")) if cmd else str(main_exe(path) or "")
    if not target:
        sys.exit(f"no program found in {path}")
    title = (store_list("amazon", refresh=False).get(gid) or {}).get("title") or gid
    store_file("installed.json", {**store_file("installed.json"), f"amazon:{gid}": {"bottle": name, "title": title, "target": target}})
    add_program(name, target, title)


def amazon_launch(name, gid, *extra):
    """Starts an Amazon game with the variables its Fuel SDK expects (entitlement, SKU), as Nile works them out."""
    info = nile_json("launch", gid, "--json")  # --json: print the command instead of running it
    cmd = info["command"]["instruction"]
    return subprocess.Popen([wine(name), cmd, *info["command"].get("arguments", []), *extra],
                            env={**env(name, cmd), **(info.get("env") or {})}, cwd=info.get("game_directory") or Path(cmd).parent)


# Cover art: Steam's own for Steam games and any game the umu database matches to a Steam app id; SteamGridDB
# (free API key) for the rest.
UMU_STORES = {"epic": "egs", "gog": "gog", "amazon": "amazon", "itch": "itchio"}


_umu_lock = threading.Lock()


def _read_json(f):
    try:
        return json.loads(f.read_text())
    except (OSError, ValueError):
        return {}  # missing, or left half-written by an older version: start over


def umu_appid(store, gid):
    """Steam app id of a game from another store, via the umu database (github.com/Open-Wine-Components/umu-database),
    which Heroic, Lutris and Bottles share. Its ids are umu-<Steam app id> for games that are also on Steam."""
    if store == "steam":
        return gid
    cache, key = CACHE / "umu.json", f"{store}:{gid}"
    with _umu_lock:
        known = _read_json(cache)
    if key not in known:
        try:
            hits = http_json("https://umu.openwinecomponents.org/umu_api.php?" + urllib.parse.urlencode(
                {"store": UMU_STORES.get(store, store), "codename": gid}))
        except (OSError, ValueError):
            return None  # offline: ask again next time
        m = re.fullmatch(r"umu-(\d+)", (hits or [{}])[0].get("umu_id") or "")
        with _umu_lock:  # covers load on several threads: re-read, add ours, replace the file whole
            known = {**_read_json(cache), key: m.group(1) if m else None}
            cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache.with_suffix(".tmp")
            tmp.write_text(json.dumps(known))
            tmp.replace(cache)
    return known[key]


def art_key(key=None):
    if key:
        store_file("art.json", {"steamgriddb": key.strip()})
    return "set" if store_file("art.json").get("steamgriddb") else "not set (games not on Steam get a generic icon)"


def cover_art(store, gid, title, fetch=True):
    """Cached PNG cover (256 px tall) for a store game, or None."""
    out = CACHE / "art" / f"{store}-{re.sub(r'[^A-Za-z0-9_.-]', '_', str(gid))}.png"
    miss = out.with_suffix(".none")
    if out.exists() or not fetch or (miss.exists() and time.time() - miss.stat().st_mtime < 7 * 86400):
        return out if out.exists() else None
    out.parent.mkdir(parents=True, exist_ok=True)
    for src in cover_sources(store, gid, title):
        try:
            tmp = out.with_suffix(".jpg")
            if src.startswith("http"):
                with urllib.request.urlopen(urllib.request.Request(src, headers={"User-Agent": "WindowsPortal"}), timeout=30) as r:
                    tmp.write_bytes(r.read())
            else:  # Steam's own copy on disk
                shutil.copyfile(src, tmp)
            ok = subprocess.run(["sips", "-s", "format", "png", "--resampleHeight", "256", str(tmp), "--out", str(out)],
                                capture_output=True).returncode == 0
            tmp.unlink(missing_ok=True)
            if ok:
                return out
        except (OSError, ValueError, KeyError, IndexError):
            pass  # next source
    miss.touch()  # don't ask again for a week
    return None


def cover_sources(store, gid, title):
    """Where a cover might be, best first (a generator: later ones are only looked up if earlier ones fail)."""
    appid = umu_appid(store, gid)
    if appid:  # Steam's client keeps its artwork; it has covers the CDN's old addresses no longer serve
        for b in bottles():
            cache = steam_root(b) / "appcache/librarycache" / str(appid)
            for name in ("library_600x900*.jpg", "library_capsule*.jpg", "header.jpg"):
                yield from map(str, sorted(cache.rglob(name)) if cache.is_dir() else [])
    if cover := (store_list(store, refresh=False).get(str(gid)) or {}).get("cover"):
        yield cover
    if store == "gog":
        try:
            if href := (http_json(f"https://api.gog.com/v2/games/{gid}").get("_links") or {}).get("boxArtImage", {}).get("href"):
                yield href
        except (OSError, ValueError):
            pass
    if appid:
        yield f"https://cdn.akamai.steamstatic.com/steam/apps/{appid}/library_600x900.jpg"
        yield f"https://cdn.akamai.steamstatic.com/steam/apps/{appid}/header.jpg"
    if key := store_file("art.json").get("steamgriddb"):
        auth = {"Authorization": f"Bearer {key}"}
        try:
            found = http_json("https://www.steamgriddb.com/api/v2/search/autocomplete/" + urllib.parse.quote(title), auth).get("data")
            grids = found and http_json(f"https://www.steamgriddb.com/api/v2/grids/game/{found[0]['id']}?dimensions=600x900", auth).get("data")
        except (OSError, ValueError):
            grids = None
        if grids:
            yield grids[0]["url"]


def store_cli(cmd, *a):
    if cmd == "login":
        print(store_login(*a))
    elif cmd == "logout":
        store_logout(*a)
    elif cmd == "list":
        for gid, g in store_list(*a).items():
            print(f"{gid}\t{g['title']}" + ("\t[Mac]" if g.get("mac") else "") +
                  (f"\t(installed in {g['installed']})" if g.get("installed") else ""))
    elif cmd == "install":
        print(store_install(*a))
    elif cmd == "mac":
        print(store_mac(*a))
    elif cmd == "play":
        p = store_play(*a)
        if hasattr(p, "wait"):
            p.wait()
    else:
        sys.exit(__doc__)


def mac_app(name, target, title=None):
    title = (title or Path(target).stem).replace("/", "-")
    app = APPS / f"{title}.app"
    owner = app / "Contents/MacOS/launch"
    if owner.exists() and f"WINEPREFIX={shlex.quote(str(bottle(name)))} " not in owner.read_text():
        app = APPS / f"{title} ({name}).app"  # same program in another bottle: don't clobber its app
    (app / "Contents/MacOS").mkdir(parents=True, exist_ok=True)
    exports = " ".join(f"{k}={shlex.quote(v)}" for k, v in wine_env(name, target).items())
    script = app / "Contents/MacOS/launch"
    me = shlex.quote(sys.executable) + ("" if FROZEN else " " + shlex.quote(str(Path(__file__).resolve())))
    me = f"WINEPREFIX={shlex.quote(str(bottle(name)))} exec {me}"  # marks the bottle for the owner check above
    if hit := launcher_app_of(name, target):  # via Legendary/Nile for the login token, so through this script
        script.write_text(f"#!/bin/sh\n{me} store play {hit[0]} {shlex.quote(hit[1])}\n")
    elif steam_exe(name, "steam.exe" if steam_appid(name, target) else target):
        # through run(): Steam updates itself after it starts and overwrites the webhelper stand-in, and only run()
        # keeps watching to put it back (guard_webhelper); a one-off fix in this script left Steam's window black
        script.write_text(f"#!/bin/sh\n{me} run {shlex.quote(name)} {shlex.quote(target)}\n")
    else:
        script.write_text(f"#!/bin/sh\ncd {shlex.quote(str(Path(target).parent))}\n"
                          f"export {exports}\nexec {shlex.quote(wine(name))} start /unix {shlex.quote(target)}\n")
    script.chmod(0o755)
    plist = {"CFBundleExecutable": "launch", "CFBundleName": title, "CFBundlePackageType": "APPL",
             "CFBundleIdentifier": f"local.windowsportal.{name}.{zlib.crc32(target.encode())}", "LSUIElement": True}
    (app / "Contents/Resources").mkdir(exist_ok=True)
    if app_icon(name, target, app / "Contents/Resources/icon.icns"):
        plist["CFBundleIconFile"] = "icon"
    (app / "Contents/Info.plist").write_bytes(plistlib.dumps(plist))
    subprocess.run(["touch", str(app)])  # makes Finder drop its cached icon
    return app


def win_to_mac(name, winpath):
    """C:\\Program Files\\x.exe -> <bottle>/drive_c/Program Files/x.exe"""
    drive, _, rest = winpath.partition(":")
    return bottle(name) / "dosdevices" / f"{drive.lower()}:" / rest.lstrip("\\").replace("\\", "/")


def lnk_target(path):
    """The Windows path a .lnk points at, or None."""
    try:
        return _lnk(path)[0]
    except (OSError, ValueError, IndexError):
        return None


def lnk_icon(path):
    """(icon file, icon index) from a Windows .lnk, per [MS-SHLLINK]."""
    target, icon, index = _lnk(path)
    return (icon, index) if icon and "%" not in icon else (target, 0)


def _lnk(path):
    b = Path(path).read_bytes()
    u32 = lambda o: int.from_bytes(b[o:o + 4], "little")
    flags, index, off = u32(20), int.from_bytes(b[56:60], "little", signed=True), 76
    target = None
    if flags & 1:  # LinkTargetIDList
        off += 2 + int.from_bytes(b[off:off + 2], "little")
    if flags & 2:  # LinkInfo: LocalBasePath is a NUL-terminated ANSI string
        base = off + u32(off + 16)
        target = b[base:b.index(b"\0", base)].decode("latin-1") or None
        off += u32(off)
    strings, wide = [], flags & 0x80
    for bit in (4, 8, 0x10, 0x20, 0x40):  # name, relative path, working dir, args, icon location
        if flags & bit:
            n = int.from_bytes(b[off:off + 2], "little") * (2 if wide else 1)
            strings.append((bit, b[off + 2:off + 2 + n].decode("utf-16-le" if wide else "latin-1")))
            off += 2 + n
    return target, dict(strings).get(0x40), index


def pe_icon(path, index=0):
    """Largest image of an .exe/.dll's icon group as PNG or single-image ICO bytes."""
    import mmap
    with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:  # big game exes never load fully
        u16 = lambda o: int.from_bytes(m[o:o + 2], "little")
        u32 = lambda o: int.from_bytes(m[o:o + 4], "little")
        pe = u32(0x3C)
        opt, nsec = pe + 24, u16(pe + 6)
        rsrc_rva = u32(opt + (112 if u16(opt) == 0x20B else 96) + 16)
        secs = [(u32(s + 12), u32(s + 8), u32(s + 20)) for s in range(opt + u16(pe + 20), opt + u16(pe + 20) + 40 * nsec, 40)]
        at = lambda rva: next(raw + rva - va for va, size, raw in secs if va <= rva < va + size)
        root = at(rsrc_rva)

        def entries(d):
            return [(u32(e), u32(e + 4)) for e in range(root + d + 16, root + d + 16 + 8 * (u16(root + d + 12) + u16(root + d + 14)), 8)]

        def resources(rtype):  # [(id, bytes)] taking the first language of each
            out = []
            for tid, toff in entries(0):
                if tid == rtype:
                    for rid, roff in entries(toff & 0x7FFFFFFF):
                        leaf = root + (entries(roff & 0x7FFFFFFF)[0][1])
                        out.append((rid, m[at(u32(leaf)):at(u32(leaf)) + u32(leaf + 4)]))
            return out

        groups, images = resources(14), dict(resources(3))
        grp = dict(groups).get(-index) if index < 0 else groups[index][1] if index < len(groups) else None
        if not grp:
            return None
        best = max((grp[6 + 14 * i:20 + 14 * i] for i in range(int.from_bytes(grp[4:6], "little"))),
                   key=lambda e: ((e[0] or 256), int.from_bytes(e[6:8], "little")))
        data = images[int.from_bytes(best[12:14], "little")]
    if data[:4] == b"\x89PNG":
        return data
    return b"\0\0\1\0\1\0" + best[:12] + (22).to_bytes(4, "little") + data


def icon_png(name, target, size=256):
    """Cached PNG of a .lnk/.exe/.ico's icon, or None if there's nothing usable."""
    out = CACHE / "icons" / f"{zlib.crc32(f'{name}|{target}'.encode())}-{size}.png"
    if out.exists():
        return out
    try:
        src, index = lnk_icon(target) if target.lower().endswith(".lnk") else (target, 0)
        if src and ":" in src[:3]:
            src = str(win_to_mac(name, src))
        if not src or not os.path.exists(src):
            return None
        img = Path(src).read_bytes() if src.lower().endswith(".ico") else pe_icon(src, index)
        if not img:
            return None
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".src")
        tmp.write_bytes(img)
        ok = subprocess.run(["sips", "-s", "format", "png", "-z", str(size), str(size), str(tmp), "--out", str(out)],
                            capture_output=True).returncode == 0
        tmp.unlink()
        return out if ok else None
    except (OSError, ValueError, IndexError, StopIteration, KeyError):
        return None  # malformed or unusual file: generic icon rather than failing


def app_icon(name, target, dest):
    """Writes dest .icns; False means keep the generic icon."""
    png = icon_png(name, target)
    return bool(png) and subprocess.run(["sips", "-s", "format", "icns", str(png), "--out", str(dest)],
                                        capture_output=True).returncode == 0


def delete(name):
    kill(name)
    prefix = f"WINEPREFIX={shlex.quote(str(bottle(name)))} "
    for s in APPS.glob("*.app/Contents/MacOS/launch"):
        if prefix in s.read_text():
            shutil.rmtree(s.parents[2])
    shutil.rmtree(bottle(name))
    lib = library()
    if lib.pop(name, None) is not None:
        save_library(lib)


def export(name, dest):
    kill(name)  # flushes the registry to disk
    print(shutil.make_archive(dest, "gztar", HOME, name))


def import_(archive):
    with tarfile.open(archive) as t:
        tops = {m.name.split("/")[0] for m in t.getmembers()}
        if len(tops) != 1:
            sys.exit("not a Windows Portal bottle archive")
        bottle(name := tops.pop(), exists=False)
        if (HOME / name).exists():
            sys.exit(f"bottle {name} already exists")
        HOME.mkdir(parents=True, exist_ok=True)
        t.extractall(HOME, filter="tar")  # rejects absolute and ../ paths
    print(name)


def package(dest=Path.home() / "Applications"):
    """Builds Windows Portal.app around this script and the Python running it: quick, for this Mac only. For an app to
    share (Python bundled, signed, notarized, with the native engine's loader) use scripts/build-app.sh."""
    if FROZEN:
        sys.exit("this is already the packaged app")
    app = Path(dest) / "Windows Portal.app"
    shutil.rmtree(app, ignore_errors=True)
    (app / "Contents/MacOS").mkdir(parents=True)
    (app / "Contents/Resources").mkdir()
    shutil.copy(__file__, app / "Contents/Resources/portal.py")
    shutil.copy(Path(__file__).with_name("icon.png"), app / "Contents/Resources/icon.png")  # library's fallback icon
    subprocess.run(["sips", "-s", "format", "icns", "-z", "512", "512", str(Path(__file__).with_name("icon.png")),
                    "--out", str(app / "Contents/Resources/icon.icns")], check=True, capture_output=True)
    # ponytail: pins this machine's Python (3.11.4+); bundle Python with PyInstaller (scripts/build-app.sh) to share the app.
    os.symlink(sys.executable, app / "Contents/MacOS/python")  # not realpath: python3 keeps working across 3.x upgrades
    ui = sorted(Path(__file__).resolve().with_name("ui").glob("*.swift"))
    subprocess.run(["swiftc", "-O", "-parse-as-library", "-o", str(app / "Contents/MacOS/WindowsPortal"), *map(str, ui)], check=True)
    (app / "Contents/Info.plist").write_bytes(plistlib.dumps({
        "CFBundleExecutable": "WindowsPortal", "CFBundleName": "Windows Portal", "CFBundleDisplayName": "Windows Portal",
        "CFBundleIdentifier": "local.windowsportal", "CFBundlePackageType": "APPL", "CFBundleIconFile": "icon",
        "CFBundleShortVersionString": "1.0", "NSHighResolutionCapable": True}))
    print(app)


def drive_c(name):
    subprocess.run(["open", bottle(name) / "drive_c"])


# ---------- the app's backend: the SwiftUI window (ui/) talks to this over stdin/stdout ----------
PLAYED = DATA / "played.json"
_art_slots = threading.BoundedSemaphore(4)  # covers load as tiles scroll into view; don't open 50 downloads at once


def played():
    return json.loads(PLAYED.read_text()) if PLAYED.exists() else {}


def mark_played(key):
    PLAYED.parent.mkdir(parents=True, exist_ok=True)
    PLAYED.write_text(json.dumps({**played(), key: time.time()}))


def ui_info():
    """What the window needs once: engines, stores, the installer catalog, licenses."""
    return {"engines": {k: {"name": ENGINE_NAMES[k], "installed": p.exists(), "graphics": GRAPHICS[k]} for k, p in ENGINES.items()},
            "stores": STORES, "renderers": RENDERERS, "catalog": list(catalog()), "archives": ARCHIVES,
            "d3dmetal_accepted": bool(d3dmetal_accepted()), "d3dmetal_license": D3DMETAL_LICENSE,
            "arm64_missing": arm64_missing(), "art_key": art_key()}


def ui_library():
    """Bottles and every program in them (Steam sync first, so new Steam installs appear)."""
    for b in bottles():  # the app refreshes when opened and when you come back to it: a good time to clear leftovers
        reap(b)
    err = None
    try:
        sync_steam()
    except (SystemExit, Exception) as e:
        err = f"Steam games: {e}"
    try:
        mac = {a for a, g in store_list("steam").items() if g.get("mac")}
    except (SystemExit, Exception):
        mac = set()
    seen = played()
    items = []
    for b in bottles():
        for t, p in programs(b).items():
            appid = steam_appid_of(b, t)
            items.append({"title": t, "bottle": b, "target": p, "icon": icon_png(b, p, 128), "appid": appid,
                          "mac": appid in mac, "played": seen.get(f"{b}|{p}", 0)})
    return {"bottles": [{"name": b, "engine": engine(b), "graphics": graphics(b)} for b in bottles()],
            "items": items, "error": err}


def ui_store(store, refresh=False):
    """A store's library; refresh=False answers from the cached list at once."""
    seen = played()
    games = store_list(store, refresh=refresh)
    return {"connected": store_connected(store),
            "games": [{**g, "id": gid, "art": cover_art(store, gid, g["title"], fetch=False),
                       "played": seen.get(f"{store}|{gid}", 0)} for gid, g in games.items()]}


def ui_art(store, gid, title):
    with _art_slots:
        return cover_art(store, gid, title)


def ui_art_key(key):
    art_key(key)
    for f in (CACHE / "art").glob("*.none"):  # ask again for the ones that had none
        f.unlink()


def ui_detail(name, target, title):
    eng = engine(name)
    files = target if not target.lower().endswith(".lnk") else str(win_to_mac(name, lnk_target(target) or "C:\\"))
    layer = game_layer(name, target)  # what it runs with; "graphics" stays the bottle's, which the picker compares to
    return {"engine": ENGINE_NAMES[eng], "graphics": graphics(name), "graphics_name": RENDERERS.get(layer, layer),
            "options": GRAPHICS[eng], "own": set_game(name, target), "added": title in library().get(name, {}), "files": files}


def ui_compat(appid, name=None):
    """Highball's verdict for a Steam app id, with a hint when the bottle could use its best renderer."""
    d = compat(appid)
    best = (d.get("game") or {}).get("renderer")
    hint = (" (Graphics… to switch)" if name and best in GRAPHICS[engine(name)] and best != graphics(name) else
            " (not on the native engine)" if name and engine(name) == "arm64" and best in ("d3dmetal", "dxmt") else "")
    return {"verdict": (compat_verdict(d) or "Not in the compatibility database") + hint, "blocked": compat_blocked(d),
            "url": d.get("url", "https://gethighball.com/database/")}


def ui_play(name, target, title, force=False, both=False):
    """Launches a library program; first returns {"blocked": verdict} if Highball says it can't run, or
    {"other_steam": bottle} if it starts Steam while another bottle's Steam runs (both is then the answer)."""
    appid = steam_appid_of(name, title)
    if not force and appid and compat_blocked(d := compat(appid, cached_only=True)):
        return {"blocked": compat_verdict(d)}
    if not both and (steam_exe(name, target) or steam_appid(name, target)) and (other := steam_elsewhere(name)):
        return {"other_steam": other}
    mark_played(f"{name}|{target}")
    run(name, target, wait=False)
    return {}


def ui_store_play(store, gid):
    mark_played(f"{store}|{gid}")
    store_play(store, gid)


_size_slots = threading.BoundedSemaphore(3)  # tiles ask for sizes as they scroll into view: a few du's at a time
_size_lock = threading.Lock()
_sizes = None  # path -> [bytes, when measured], from CACHE/sizes.json


def folder_size(path, max_age=86400):
    """Bytes a folder takes on disk (du), remembered for a day: measuring a big game reads every file."""
    global _sizes
    path = str(Path(path).resolve())
    with _size_lock:
        if _sizes is None:
            f = CACHE / "sizes.json"
            _sizes = json.loads(f.read_text()) if f.exists() else {}
        hit = _sizes.get(path)
    if hit and time.time() - hit[1] < max_age:
        return hit[0]
    with _size_slots:
        out = subprocess.run(["du", "-sk", path], capture_output=True, text=True).stdout.split()
    n = int(out[0]) * 1024 if out else None
    with _size_lock:
        _sizes[path] = [n, time.time()]
        CACHE.mkdir(parents=True, exist_ok=True)
        (CACHE / "sizes.json").write_text(json.dumps(_sizes))
    return n


def install_folder(name, target):
    """The folder a program was installed into: the one under Program Files, C:\\Games or Steam's common folder
    that holds it, else the program's own folder."""
    p = target
    if p.lower().endswith(".lnk"):
        if not (w := lnk_target(p)):
            return None
        p = str(win_to_mac(name, w))
    parts = Path(p).parts
    tops = [i for i, x in enumerate(parts[:-2]) if x.lower() in ("program files", "program files (x86)", "games", "common")]
    folder = Path(*parts[:tops[-1] + 2]) if tops else Path(p).parent
    return folder if folder.is_dir() else None


def gog_bytes(text):
    """GOG's sizes are text, e.g. "1.2 GB"."""
    n, unit = (text.split() + ["B"])[:2]
    return int(float(n) * 1024 ** "B KB MB GB TB".split().index(unit.upper())) if unit.upper() in "B KB MB GB TB".split() else 0


def ui_program_size(name, target):
    f = install_folder(name, target)
    return folder_size(f) if f else None


def ui_game_size(store, gid):
    """{"bytes", "download"}: what an installed store game takes on disk, else its download (asks the store)."""
    gid = str(gid)
    g = store_list(store, refresh=False).get(gid) or {}
    if store == "steam":
        return {"bytes": g.get("size"), "download": False}
    if g.get("installed"):
        r = store_file("installed.json").get(f"{store}:{gid}") or {}
        folder = ((epic_installed().get(gid) or (None,))[0] if store == "epic" else
                  next((x["path"] for x in nile_file("installed") if x["id"] == gid), None) if store == "amazon" else
                  install_folder(r["bottle"], r["target"]) if r.get("target") else None)
        return {"bytes": folder_size(folder), "download": False} if folder else None
    if store == "epic":
        m = (legendary_json("info", gid, "--platform", "Windows", "--json") or {}).get("manifest") or {}
        return {"bytes": m.get("download_size"), "download": True} if m.get("download_size") else None
    if store == "gog":
        d = http_json(f"https://embed.gog.com/account/gameDetails/{gid}.json", gog_auth())
        langs = {lang: files for lang, files in d.get("downloads", [])}
        files = (langs.get("English") or next(iter(langs.values()), {})).get("windows") or []
        return {"bytes": sum(gog_bytes(f.get("size", "")) for f in files), "download": True} if files else None
    if store == "itch":
        ups = http_json(f"https://api.itch.io/games/{g['game_id']}/uploads?download_key_id={gid}", itch_auth()).get("uploads", [])
        win = [u for u in ups if itch_windows(u) and not u.get("demo") and "demo" not in (u.get("traits") or [])]
        return {"bytes": win[0].get("size"), "download": True} if win and win[0].get("size") else None
    return None  # Amazon: Nile doesn't say before installing


def ui_bottle_size(name):
    return folder_size(bottle(name))


def ui_bottle(name):
    """A bottle's settings for Manage Bottles, from its config (instant)."""
    eng = engine(name)
    return {"engine": eng, "graphics": graphics(name), "options": GRAPHICS[eng], "display": display(name),
            "sync": sync_mode(name) if eng == "wine10" else None}


def ui_bottle_wine(name):
    """The settings only Wine's registry knows; starting the bottle's wineserver can take ~10 s."""
    return {"keys": keys(name), "winver": winver(name)}


def api():
    """What the app may call (serve() and its workers)."""
    return {f.__name__: f for f in (
        ui_info, ui_library, ui_store, ui_art, ui_art_key, ui_detail, ui_compat, ui_play, ui_store_play, ui_bottle,
        ui_bottle_wine, ui_program_size, ui_game_size, ui_bottle_size, umu_appid, store_install, store_mac,
        store_login_start, store_login, store_logout, set_game, accept_d3dmetal, install, install_file, add_program,
        remove_program, mac_app, run, kill, new, winver, keys, set_graphics, sync_mode, display, set_engine, drive_c,
        steam_repair, export, import_, delete, get_engine, tricks)}


def answer(req):
    """Runs one request: {"ok": result} or {"error": message}."""
    try:
        return {"ok": api()[req["call"]](*req.get("args", []), **req.get("kw", {}))}
    except SystemExit as e:
        return {"error": str(e.code or "failed")}
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


def to_json(reply):
    return json.dumps(reply, default=lambda o: str(o) if isinstance(o, Path) else None)


def quiet_stdio():
    """Takes over stdin/stdout for replies: print() and child processes go to stderr, and never read our input
    (Wine's console reads its stdin). Returns (requests, replies)."""
    requests, replies = os.fdopen(os.dup(0)), os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)
    os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
    return requests, replies


_jobs, _cancelled = {}, set()  # job id -> worker process; jobs asked to stop


def cancel(job):
    """Stops a job: its worker and everything it started (downloads, installers, Legendary...) share a process group."""
    _cancelled.add(job)
    if p := _jobs.get(job):
        for sig, wait in ((signal.SIGTERM, 3), (signal.SIGKILL, 0)):
            try:
                os.killpg(p.pid, sig)
            except OSError:
                return
            try:
                return p.wait(wait) if wait else None
            except subprocess.TimeoutExpired:
                pass


def run_job(job, req):
    """Runs a request in its own worker process (portal.py worker), so cancel() can stop it."""
    me = [sys.executable] + ([] if FROZEN else [str(Path(__file__).resolve())])
    p = subprocess.Popen([*me, "worker"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, start_new_session=True)
    _jobs[job] = p
    try:
        out, _ = p.communicate(json.dumps(req))
    finally:
        _jobs.pop(job, None)
    if job in _cancelled:
        _cancelled.discard(job)
        return {"error": "Cancelled"}
    lines = out.strip().splitlines()
    return json.loads(lines[-1]) if lines else {"error": f"stopped unexpectedly ({p.returncode})"}


def worker():
    requests, replies = quiet_stdio()
    replies.write(to_json(answer(json.loads(requests.read()))) + "\n")


def serve():
    """JSON lines on stdin: {"id", "call", "args", "kw", "job"?}; answers {"id", "ok"} or {"id", "error"} on stdout.
    Each call runs on its own thread, so a slow one never holds up the rest; one with a job id runs in a worker
    process, which {"call": "cancel", "args": [job]} stops."""
    requests, replies = quiet_stdio()
    lock = threading.Lock()

    def handle(req):
        if req["call"] == "cancel":
            reply = {"ok": cancel(*req["args"]) and None}
        elif req.get("job"):
            reply = run_job(req["job"], {k: req[k] for k in ("call", "args", "kw") if k in req})
        else:
            reply = answer(req)
        with lock:
            replies.write(to_json({"id": req["id"], **reply}) + "\n")
            replies.flush()
    for line in requests:  # closes when the app quits; calls still running (an install) finish first
        threading.Thread(target=handle, args=(json.loads(line),)).start()


def gui():
    """Builds the app around this script (only when ui/ changed) and opens it."""
    app = CACHE / "Windows Portal.app"
    ui = sorted(Path(__file__).resolve().with_name("ui").glob("*.swift"))
    exe = app / "Contents/MacOS/WindowsPortal"
    if not exe.exists() or max(f.stat().st_mtime for f in ui) > exe.stat().st_mtime:
        package(CACHE)
    shutil.copy(__file__, app / "Contents/Resources/portal.py")
    subprocess.run(["open", app])


if __name__ == "__main__":
    cmd, *a = sys.argv[1:] or ["gui"]
    cmds = {"gui": gui, "serve": serve, "worker": worker, "setup": setup, "package": package,
            "engine": lambda n, e=None: set_engine(n, e) if e else print(engine(n)),
            "winver": lambda n, v=None: print(winver(n, v)), "keys": lambda n, v=None: print(keys(n, v)),
            "store": store_cli, "get-engine": get_engine, "accept-d3dmetal": accept_d3dmetal,
            "display": lambda n, m=None: print(display(n, m)), "copy-games": lambda s, d: print("\n".join(copy_games(s, d))), "steam-repair": lambda n: print(steam_repair(n)),
            "game": lambda n, prog, k=None, v=None: print(set_game(n, prog, k, v)), "art-key": lambda k=None: print(art_key(k)),
            "report": lambda n, prog, v, *note: print(report(n, prog, v, " ".join(note))), "reports": lambda: print(report_text()),
            "report-url": lambda n, prog: print(report_url(n, prog)),
            "graphics": lambda n, g=None: print(set_graphics(n, g) if g else graphics(n)),
            "sync": lambda n, m=None: print(sync_mode(n, m)),
            "compat": lambda g, *more: print(compat_report(" ".join((g, *more)))), "new": new, "run": run, "tricks": tricks, "install": install, "steam-sync": lambda: print(sync_steam()), "add": add_program, "remove": remove_program,
            "app": lambda n, f, t=None: print(mac_app(n, f, t)), "kill": kill, "export": export,
            "import": import_, "delete": delete, "c": drive_c, "config": lambda n: run(n, "winecfg"),
            "list": lambda: print("\n".join(bottles())), "catalog": lambda: print("\n".join(catalog())),
            "programs": lambda n: print("\n".join(f"{k}\t{v}" for k, v in programs(n).items()))}
    if cmd not in cmds:
        sys.exit(__doc__)
    cmds[cmd](*a)
