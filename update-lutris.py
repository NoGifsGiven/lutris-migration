#!/usr/bin/env python3
#!/usr/bin/env python3
"""Populate Lutris from existing GOG/Wine+DOSBox game folders.
Dry-run by default. Pass --apply to write. CLOSE LUTRIS FIRST."""
import sqlite3, yaml, json, sys, time, re
from pathlib import Path

DB = Path.home() / ".local/share/lutris/pga.db"
YAML_DIR = Path.home() / ".local/share/lutris/games"
ROOTS = [Path("/home/jhcrump/mnt/games2/Lutris/gog"),
        Path("/home/jhcrump/mnt/games3/Lutris/gog")]
APPLY = "--apply" in sys.argv

MANUAL_OVERRIDES = {
    "dragons-lair": "dragons_lair_trilogy",
    "elder-scrolls-v-skyrim": "the_elder_scrolls_v_skyrim_special_edition",
    "leisure-suit-larry": "leisure_suit_larry_reloaded",
    "swat-4-gold": "swat_4_gold_edition",
    "wing-commander-iv": "wing_commander_4_the_price_of_freedom",
    "witcher-2": "the_witcher_2",
    "blood-2-the-blood-group": "blood_2_the_chosen_expansion",
    "doom-ii-master-levels": "doom_ii_master_levels_game",
    "quake": "quake_the_offering_game",
    "quake-ii-original": "quake_ii_quad_damage_game",
    "star-wars-battlefront-classic-2004": "star_wars_battlefront",
    "star-wars-battlefront-ii-classic-2005": "star_wars_battlefront_ii",
    "star-wars-dark-forces-classic-1995": "star_wars_dark_forces",
    "star-wars-x-wing-1993": "star_wars_xwing_1993",
    "star-wars-x-wing-collectors-cd-1994": "star_wars_xwing_collectors_cd_1994",
    "wolfenstein-3d": "wolfenstein3d",
}

EXCLUDED_REL_PREFIXES = (
    "windows/", "ProgramData/", "users/Public/",
    "Program Files/Internet Explorer/", "Program Files/Windows Media Player/",
    "Program Files/Common Files/", "Program Files/Windows NT/",
    "Program Files (x86)/Internet Explorer/",
    "Program Files (x86)/Windows Media Player/",
    "Program Files (x86)/Common Files/",
    "Program Files (x86)/Windows NT/",
)
EXCLUDED_DIRS = {"_commonredist", "redist", "__redist", "_redist",
                "dotnetfx", "directx", "vcredist", "__support", "set_config"}
JUNK_EXACT = {
    "unins000.exe", "uninstall.exe", "dxsetup.exe", "setup.exe",
    "oalinst.exe", "gameuxinstallhelper.exe", "dotnetfx.exe",
    "unitycrashhandler.exe", "unitycrashhandler64.exe",
    "language_setup.exe", "syscheck.exe", "register.exe",
    "ipxconfig.exe", "dxcfg.exe", "nglide_config.exe",
    "goglauncher.exe", "gogguardian.exe",
    "tes construction set.exe", "game configurator.exe",
    "coherentui_host.exe",
    "createlocalizationpackage.exe",
    "website.exe",
}
JUNK_PREFIX = ("vcredist", "vc_redist", "directx", "dotnet", "xnafx",
                "physx", "ueprereqsetup", "vcrun", "msvc", "easyanticheat",
                "battleye", "_unins", "unitycrash")
JUNK_SUFFIX = ("editor.exe", "ed.exe", "serverlauncher.exe", "_be.exe",
                 "benchmark.exe", "benchmarktool.exe")

def excluded(rel_posix, parts_lower):
    if any(rel_posix.startswith(p) for p in EXCLUDED_REL_PREFIXES): return True
    if parts_lower & EXCLUDED_DIRS: return True
    if any(p.endswith("_data") for p in parts_lower): return True  # Unity sub-helpers
    return False

def junk(name_lower):
    if name_lower in JUNK_EXACT: return True
    if any(name_lower.startswith(p) for p in JUNK_PREFIX): return True
    if any(name_lower.endswith(s) for s in JUNK_SUFFIX): return True
    return False

def parse_info_task(info_path: Path):
    try:
        data = json.loads(info_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    game_tasks = [t for t in (data.get("playTasks") or [])
                if t.get("category") == "game"
                and t.get("type") == "FileTask"
                and t.get("path")]
    if not game_tasks: return None
    def pri(t):
        prim = t.get("isPrimary") is True
        univ = t.get("languages") == ["*"]
        return (0 if prim and univ else 1 if univ else 2 if prim else 3)
    game_tasks.sort(key=pri)
    primary = game_tasks[0]
    raw_path = primary["path"].replace("\\", "/").lstrip("/")
    working = (primary.get("workingDir") or "").replace("\\", "/").lstrip("/")
    abs_target = (info_path.parent / raw_path).resolve()
    ext = abs_target.suffix.lower()

    if abs_target.name.lower() == "dosbox.exe":
        args = primary.get("arguments", "")
        conf_rels = re.findall(r'-conf\s+"([^"]+)"', args) or re.findall(r'-conf\s+(\S+)', args)
        wd = (info_path.parent / working).resolve() if working else info_path.parent
        ordered = sorted(conf_rels, key=lambda c: ("_single.conf" in c.lower(), c))
        valid = []
        for c in ordered:
            cp = (wd / c.replace("\\", "/").lstrip("/")).resolve()
            if cp.is_file(): valid.append(str(cp))
        if not valid: return None
        extras = " ".join(f'-conf "{c}"' for c in valid[1:]) if len(valid) > 1 else None
        return {"path": valid[0], "runner": "dosbox", "args": extras}

    if ext != ".exe":
        if abs_target.is_file():
            return {"path": str(abs_target), "runner": "linux",
                    "args": primary.get("arguments") or None}
        return None

    if abs_target.is_file():
        return {"path": str(abs_target), "runner": "wine",
                "args": primary.get("arguments") or None}
    return None


def pick_from_info(prefix_dir: Path, appid_quoted: str):
    appid = (appid_quoted or "").strip("'\"")
    search = []
    if (prefix_dir / "drive_c").is_dir(): search.append(prefix_dir / "drive_c")
    search.append(prefix_dir)
    for root in search:
        infos = list(root.rglob("goggame-*.info"))
        if not infos: continue
        if appid:
            preferred = [p for p in infos if p.stem == f"goggame-{appid}"]
            if preferred: infos = preferred
        infos.sort(key=lambda p: len(p.relative_to(root).parts))
        for info in infos:
            r = parse_info_task(info)
            if r: return r
    return None

def pick_heuristic(prefix_dir: Path, game_name: str):
    drive_c = prefix_dir / "drive_c"
    if not drive_c.is_dir(): return None, []
    cands = []
    for exe in drive_c.rglob("*.exe"):
        if not exe.is_file(): continue
        rel = exe.relative_to(drive_c)
        if excluded(rel.as_posix(), {x.lower() for x in rel.parts}): continue
        if junk(exe.name.lower()): continue
        unity = (exe.parent / f"{exe.stem}_Data").is_dir()
        cands.append((exe, unity))
    if not cands: return None, []
    simple = "".join(c.lower() for c in (game_name or "") if c.isalnum())
    def score(item):
        p, unity = item
        rel = p.relative_to(drive_c)
        parent = "".join(c.lower() for c in rel.parts[-2] if c.isalnum()) if len(rel.parts) >= 2 else ""
        nm = -1 if (simple and parent and (simple in parent or parent in simple)) else 0
        return (-int(unity), nm, len(rel.parts), -p.stat().st_size)
    cands.sort(key=score)
    return cands[0][0], [c[0] for c in cands]

def main():
    if not DB.exists(): sys.exit(f"DB not found: {DB}")
    YAML_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row

    sg_rows = conn.execute(
        "select slug, lutris_slug, name, appid from service_games where service='gog'"
    ).fetchall()
    by_under = {r["slug"]: r for r in sg_rows}
    by_hyphen = {(r["lutris_slug"] or r["slug"].replace("_", "-")): r for r in sg_rows}
    already = {r["slug"] for r in conn.execute("select slug from games where installed=1")}

    plans, skipped = [], []
    for root in ROOTS:
        if not root.is_dir():
            print(f"WARN missing root: {root}"); continue
        for folder in sorted(root.iterdir()):
            if not folder.is_dir(): continue
            slug_h = folder.name
            override = MANUAL_OVERRIDES.get(slug_h)
            if override:
                sg = by_under.get(override); match = "MANUAL"
            else:
                sg = by_under.get(slug_h.replace("-", "_")) or by_hyphen.get(slug_h)
                match = "auto"
            if not sg:
                skipped.append((slug_h, "no GOG library match")); continue
            lutris_slug = sg["lutris_slug"] or slug_h
            if lutris_slug in already: continue

            info = pick_from_info(folder, sg["appid"])
            if info:
                exe, runner, info_args = info["path"], info["runner"], info["args"]
                pick = "INFO"; alts = 0
            else:
                exe_path, cands = pick_heuristic(folder, sg["name"])
                if not exe_path:
                    skipped.append((slug_h, "no .info and no usable .exe")); continue
                exe, runner, info_args = str(exe_path), "wine", None
                pick = "HEUR"; alts = max(0, len(cands) - 1)

            plans.append({"slug": lutris_slug, "name": sg["name"], "appid": sg["appid"],
                        "exe": exe, "runner": runner, "args": info_args,
                        "match": match, "pick": pick, "alts": alts})

    info_n = sum(1 for p in plans if p["pick"] == "INFO")
    dosbox_n = sum(1 for p in plans if p["runner"] == "dosbox")
    manual_n = sum(1 for p in plans if p["match"] == "MANUAL")
    print(f"=== {len(plans)} to add | {info_n} INFO / {len(plans)-info_n} HEUR | "
        f"{dosbox_n} DOSBox / {len(plans)-dosbox_n} Wine | "
        f"{manual_n} manual override | {len(skipped)} skipped ===\n")
    for p in plans:
        flags = [p["pick"]]
        if p["match"] == "MANUAL": flags.append("MANUAL")
        flags.append("DOSBOX" if p["runner"] == "dosbox" else "WINE")
        alt = f" ({p['alts']} other candidates)" if p['alts'] else ""
        argstr = f"  args: {p['args']}" if p['args'] else ""
        print(f"[{' '.join(flags)}] [{p['slug']}] {p['name']}\n  exe: {p['exe']}{alt}")
        if argstr: print(argstr)
    if skipped:
        print()
        for slug, reason in skipped:
            print(f"SKIP {slug}: {reason}")

    if not APPLY:
        print(f"\n(dry run — re-run with --apply to write)")
        return

    now = int(time.time())
    for i, p in enumerate(plans):
        configpath = f"{p['slug']}-{now + i}"
        platform = ("DOS" if p["runner"] == "dosbox"
            else "Linux" if p["runner"] == "linux"
            else "Windows")
        conn.execute("""
            insert into games (name, slug, platform, runner, installed, installed_at,
                                configpath, service, service_id, directory,
                                has_custom_banner, has_custom_icon,
                                has_custom_coverart_big, playtime)
            values (?, ?, ?, ?, 1, ?, ?, 'gog', ?, '', 0, 0, 0, 0.0)
        """, (p["name"], p["slug"], platform, p["runner"], now + i, configpath, p["appid"]))
        if p["runner"] == "dosbox":
            game_yaml = {"main_file": p["exe"]}
            if p["args"]: game_yaml["args"] = p["args"]
        else:
            game_yaml = {"exe": p["exe"]}
            if p["args"]: game_yaml["args"] = p["args"]
        (YAML_DIR / f"{configpath}.yml").write_text(
            yaml.safe_dump({"game": game_yaml}, sort_keys=False))
    conn.commit()
    conn.close()
    print(f"\nApplied: {len(plans)} games inserted.")

if __name__ == "__main__":
    main()
