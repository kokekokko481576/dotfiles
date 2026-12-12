"""セットアップスクリプトのテスト。dry-run だけを実行し、実機・リポジトリ・HOME を一切変更しないことを確認する。"""
import re
import subprocess
from pathlib import Path

R = Path(__file__).resolve().parents[2]
PC = R / "scripts/setup_pc.sh"
SRV = R / "scripts/setup_server_recover.sh"


def sh(*a, **kw):
    return subprocess.run(["bash", *map(str, a)], capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL, **kw)


def git_state():
    return subprocess.run(["git", "-C", str(R), "status", "--porcelain"], capture_output=True, text=True).stdout


def test_syntax():
    for f in (PC, SRV, R / "lib/setup_common.sh"):
        assert sh("-n", f).returncode == 0, f


def test_pc_dry_run_lists_only_pc_parts_and_changes_nothing():
    before = git_state()
    r = sh(PC, "--dry-run", "--only", "zsh,git")
    assert r.returncode == 0, r.stderr
    assert "setup_zsh.sh" in r.stdout and "setup_git.sh" in r.stdout and "setup_neovim.sh" not in r.stdout
    assert "docker" not in r.stdout.lower() and "tailscale" not in r.stdout.lower()                # サーバー設定は含まない
    assert git_state() == before


def test_pc_rejects_unknown_part_and_arg():
    assert sh(PC, "--dry-run", "--only", "bogus").returncode == 2
    assert sh(PC, "--nope").returncode == 2


def test_server_list_and_order():
    r = sh(SRV, "--list")
    assert r.stdout.split() == ["packages", "dotfiles", "docker", "tailscale", "ufw", "datadisk", "env", "units", "compose", "serve", "display", "verify"]


def test_server_dry_run_full_changes_nothing_and_lists_manual_steps():
    before = git_state()
    r = sh(SRV, "--dry-run")
    assert r.returncode == 0, r.stderr
    out = r.stdout
    for must in ("tailscale serve", "ufw allow in on tailscale0", "docker compose up -d --build", "本人の手作業が必要な項目"):
        assert must in out or must in out.replace("\x1b", ""), must
    assert "【本人の作業】" in out and "restic restore" in out        # 実機の状態に依らず必ず出る手作業(データ復旧)
    assert "dry-run: 何も変更しません" in out
    assert git_state() == before


def test_server_only_skip_and_bad_args():
    r = sh(SRV, "--dry-run", "--only", "ufw")
    assert "ufw default deny incoming" in r.stdout and "docker compose" not in r.stdout
    r = sh(SRV, "--dry-run", "--skip", "ufw,compose,display,docker")
    assert "ufw default deny" not in r.stdout and "docker compose up" not in r.stdout
    assert sh(SRV, "--bogus").returncode == 2


def test_no_destructive_commands_and_no_secrets():
    src = SRV.read_text(encoding="utf-8") + PC.read_text(encoding="utf-8") + (R / "lib/setup_common.sh").read_text(encoding="utf-8")
    code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
    for bad in (r"\bmkfs", r"\bwipefs", r"\bfdisk\b", r"\bparted\b", r"\bdd if=", r"rm -rf /", r"--force-reinstall", r"ufw reset"):
        assert not re.search(bad, code), bad
    assert not re.search(r"(sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{16,}|tskey-[A-Za-z0-9-]{10,}|BEGIN (RSA|OPENSSH) PRIVATE)", src)
    assert "RESTIC_PASSWORD=" not in src


def test_not_run_as_root_guard_and_idempotent_markers():
    s = SRV.read_text(encoding="utf-8")
    assert "rootでは実行しないでください" in s
    assert "cmp -s" in s and "apt_ensure" in s and "mountpoint -q" in s       # 冪等(同内容なら何もしない/導入済みなら飛ばす)
