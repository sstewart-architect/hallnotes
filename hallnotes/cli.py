# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Command line: hallnotes serve | analyze | render | batch | update"""
import argparse
import json
import sys


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hallnotes", description="Clean up and master live acoustic recordings.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="start the local web app")
    s.add_argument("--root", default=".", help="folder with your recordings (only this folder is read/written)")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--prefs", help="preferences JSON (targets and thresholds for the recommendations); default: the "
                                   "file the app's Preferences dialog saves, in ~/Library/Application Support/Hallnotes/")
    s.add_argument("--no-browser", action="store_true")
    s.add_argument("--host", default="127.0.0.1", help="address to listen on; 0.0.0.0 in a container")
    s.add_argument("--allow-network", action="store_true",
                   help="allow a --host other than this machine (0.0.0.0, a network address) outside --demo: anyone who "
                        "can reach it can read and change your recordings")
    s.add_argument("--demo", nargs="?", const="hallnotes-demo", metavar="FOLDER",
                   help="the demo: its recordings ($HALLNOTES_DEMO_URL, WAVs separated by spaces, or else a synthetic one) kept in FOLDER, "
                        "a fresh project for each visitor, nothing saved for everyone, MP3 export only")
    a = sub.add_parser("analyze", help="print analysis + recommendations for one file")
    a.add_argument("file")
    a.add_argument("--prefs", help="preferences JSON; default: the one the app's Preferences dialog saves")
    a.add_argument("--json", action="store_true", help="full JSON output")
    r = sub.add_parser("render", help="render + export from a project file or settings JSON (times in RAW seconds); "
                                      "deliverables go to hallnotes/<recording>/exports/ unless out_dir is set")
    r.add_argument("config", help="<recording>.hallnotes-project.json, or a settings JSON with a \"src\" key")
    r.add_argument("--web", action="store_true", help="also write the -19 LUFS website MP3")
    r.add_argument("--formats", default="master,cd,mp3",
                   help="files to write, comma-separated: master (24-bit), cd, mp3, master_float (32-bit float master), "
                        "cleaned (repairs and room reduction only, 32-bit float, lined up with the recording, for a DAW)")
    b = sub.add_parser("batch", help="master several recordings with one set of sound settings")
    b.add_argument("config", help="a project file or settings JSON; only sound settings are shared")
    b.add_argument("recordings", nargs="+", help="RAW recording files")
    b.add_argument("--prefs", help="preferences JSON for each recording's timing; default: the app's preferences")
    b.add_argument("--formats", default="master,cd,mp3", help="files to write, comma-separated: master, cd, mp3, master_float, cleaned")
    u = sub.add_parser("update", help="bring projects up to date with the current recommendations: new and changed "
                                      "suggestions only, never times, repairs or values you set (the old version goes to history)")
    u.add_argument("paths", nargs="+", help="project files, or folders to look for them in")
    u.add_argument("--dry-run", action="store_true", help="only report what would change")
    u.add_argument("--include-unknown", action="store_true",
                   help="also take suggestions an older project applied but whose difference may be yours")
    u.add_argument("--prefs", help="preferences JSON; default: the app's preferences")
    args = ap.parse_args(argv)

    from .measure import require_ffmpeg
    try:
        require_ffmpeg()
    except RuntimeError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    if args.cmd == "serve":
        from .server import run
        run(args.root, args.port, args.prefs, not args.no_browser, host=args.host, demo_dir=args.demo,
            allow_network=args.allow_network)
    elif args.cmd == "analyze":
        from .analysis import analyze
        from .preferences import load_prefs, user_prefs_path
        from .recommend import recommend
        res = analyze(args.file)
        recs, cfg = recommend(res, load_prefs(args.prefs or user_prefs_path()))
        if args.json:
            res.pop("peaks", None)
            res.pop("envelope", None)
            print(json.dumps({"analysis": res, "recommendations": recs, "suggested": cfg}, indent=2, default=float))
            return
        keys = ["duration", "sr", "lufs_music", "lra_music", "peak_dbfs", "true_peak", "lr_correlation", "room_dbfs",
                "room_at_target_dbfs", "music_start", "music_end", "entrance_applause", "end_applause", "clipping_runs"]
        for k in keys:
            print(f"{k:22} {res.get(k)}")
        print(f"{'noise candidates':22} {len(res['noise_candidates'])}")
        for h in res["noise_candidates"]:
            print(f"   {h['n']:2}  {h['t0']:8.2f}-{h['t1']:<8.2f} {h['kind']:7} +{h['rise_db']:4.1f} dB  {h['guess']}")
        print("\nRecommendations:")
        for x in recs:
            tag = {"warn": "!", "info": "i", "suggest": "*", "option": "+"}[x["level"]]
            print(f" {tag} {x['reason']}")
        print("\nSuggested config:\n" + json.dumps(cfg, default=float))
    elif args.cmd == "batch":
        from .batch import run_batch
        from . import pipeline
        formats = [f.strip() for f in args.formats.split(",") if f.strip()]
        if not formats or set(formats) - set(pipeline.ALL_FORMATS):
            ap.error(f"Choose one or more formats from {', '.join(pipeline.ALL_FORMATS)}.")
        return run_batch(args.config, args.recordings, formats, args.prefs)
    elif args.cmd == "update":
        from .update import run_update
        reports = run_update(args.paths, args.dry_run, args.include_unknown, args.prefs)
        return 1 if any("error" in r for r in reports) else 0
    elif args.cmd == "render":
        from . import pipeline, project
        cfg = json.load(open(args.config))
        if cfg.get("format") == project.FORMAT:          # a project file: settings + the recording it belongs to
            src, p = project.recording_from(args.config)
            cfg = dict(p.get("settings", {}), src=str(src))
        formats = [f.strip() for f in args.formats.split(",") if f.strip()]
        unknown = set(formats) - set(pipeline.ALL_FORMATS)
        if unknown:
            sys.exit(f"Unknown format(s): {', '.join(sorted(unknown))}. Choose from {', '.join(pipeline.ALL_FORMATS)}.")
        rep = pipeline.master_and_export(cfg, formats)
        if args.web:
            rep["files"].append(pipeline.web_version(cfg))
            rep["checks"].append(pipeline.check_file(rep["files"][-1], pipeline.normalize(cfg)["ceiling_db"]))
        print(json.dumps(rep, indent=2, default=float))


if __name__ == "__main__":
    sys.exit(main())
