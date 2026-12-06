#!/usr/bin/env python3
"""Restore a backup (e.g. one tools/legend_import.py merged) without the web page, as the panel's Restore button does.

Use it when the panel cannot be reached yet, for example while moving over from another panel.

    sudo systemctl stop vps2vpn
    sudo PYTHONPATH=/usr/local/lib/vps2vpn/app python3 tools/restore_local.py merged-backup.json
    sudo systemctl start vps2vpn && sudo vps2vpn apply

On a sub-server, before it joins the main server, keep its old Reality key, short id and ports instead:

    sudo PYTHONPATH=/usr/local/lib/vps2vpn/app python3 tools/restore_local.py --lines <old panel node config.json>

Run with the panel stopped, so nothing else writes the database meanwhile.
"""
import os
import json
import subprocess
import sys


def lines_only(path):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import legend_import
    from vps2vpn import db, system
    with open(path, encoding='utf-8') as f:
        lines = legend_import.convert_lines(json.load(f))
    merged = legend_import.merge_lines({'settings': db.settings()}, lines)   # refuses port clashes
    db.set_settings(**lines)
    system.open_firewall(db.settings())
    print('kept Reality key (public %s...), short id, target %s, ports %d/%s' % (
        lines['reality_public_key'][:8], lines['reality_target'], lines['reality_port'],
        merged['settings'].get('hy2_hop_range', '')))
    return 0


def main(path):
    if subprocess.run(['systemctl', 'is-active', '--quiet', 'vps2vpn']).returncode == 0:
        print('先停面板：sudo systemctl stop vps2vpn', file=sys.stderr)
        return 2
    if path == '--lines':
        return lines_only(sys.argv[2])
    from vps2vpn import certs, cluster, cores, db, system
    with open(path, encoding='utf-8') as f:
        body = json.load(f)
    s = db.settings()
    with cores.replacing_accounts(s), cluster.restoring():
        db.import_all(body)
    db.end_all_sessions()
    db.end_all_member_sessions()
    db.ensure_secrets()
    certs.ensure_self_signed_saved()
    system.open_firewall(db.settings())
    tune = system.tune_network(db.settings()['tune_network'])
    print('restored %d accounts; network tuning: %s' % (len(body.get('users') or []), tune))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))
