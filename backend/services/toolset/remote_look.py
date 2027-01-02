"""Does an ``ssh`` command only look?

``names.shell_reaches_out`` counted every ``ssh`` as a step that reaches out,
so an errand on the backup model went to Claude to read a log on another
machine, and stayed there. A command that only reads on the other machine is a look like
any other.

Pure, and it fails closed: what this cannot follow (a heredoc, a script, a
program it does not know, a file written there) is not a look. A miss costs
one Claude answer. This decides whose step it is, never what Edward may do.
"""

from __future__ import annotations

import re
from typing import Callable, Dict, FrozenSet, List, Optional, Tuple

Words = List[str]

SSH = re.compile(r"(?<!\.)\bssh\s", re.I)
_SUB = "\0"  # where a $(…) stood: its commands are checked, its words are unknown
_ASSIGN = re.compile(r"^\w+=")
_KEYWORDS = frozenset({"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "!", "{", "}", "time", "command"})

_READERS: FrozenSet[str] = frozenset("""
    cat head tail less grep egrep fgrep zcat zgrep wc ls diff cmp stat file echo printf cut tr jq cd pwd uptime df du free
    ps pgrep who w whoami id last uname nproc lscpu lsblk lsof ss netstat vmstat iostat sensors nvidia-smi ping dig host
    nslookup getent md5sum sha1sum sha256sum basename dirname realpath readlink column nl tac od strings sleep which type
    test [ [[ true false seq set export exit for
""".split())


class _Unclear(Exception):
    """The text is not a command line this can follow."""


# ------------------------------------------------------------ the shell's words --

def _parse(text: str, i: int = 0, inside: bool = False) -> Tuple[List[Words], int]:
    """The simple commands in ``text`` as words, those in ``$(…)`` and
    backticks too. A file written to is a command of its own, ``[">", file]``."""
    out: List[Words] = []
    words: Words = []
    word: Optional[str] = None
    writes = False
    depth = 0

    def end_word() -> None:
        nonlocal word, writes
        if word is not None and writes:
            if word not in ("/dev/null", "&1", "&2", "&-"):
                out.append([">", word])
            writes = False
        elif word is not None:
            words.append(word)
        word = None

    def end_command() -> None:
        nonlocal words
        end_word()
        if writes:
            raise _Unclear("a redirect to nowhere")
        if words:
            out.append(words)
        words = []

    def substitution(at: int) -> int:
        """``at`` is on ``$(`` or a backtick; the index after it."""
        if text[at] == "`":
            close = text.find("`", at + 1)
            if close < 0:
                raise _Unclear("an open backtick")
            out.extend(_parse(text[at + 1:close])[0])
            return close + 1
        if text.startswith("$((", at):
            raise _Unclear("arithmetic")
        inner, after = _parse(text, at + 2, inside=True)
        out.extend(inner)
        return after

    n = len(text)
    while i < n:
        c = text[i]
        if c == "'":
            close = text.find("'", i + 1)
            if close < 0:
                raise _Unclear("an open quote")
            word = (word or "") + text[i + 1:close]
            i = close + 1
        elif c == '"':
            word, i = word or "", i + 1
            while i < n and text[i] != '"':
                if text[i] == "\\" and i + 1 < n:
                    word += text[i + 1] if text[i + 1] in '"\\$`' else text[i:i + 2]
                    i += 2
                elif text[i] == "`" or text.startswith("$(", i):
                    word, i = word + _SUB, substitution(i)
                else:
                    word, i = word + text[i], i + 1
            if i >= n:
                raise _Unclear("an open quote")
            i += 1
        elif c == "\\":
            if text[i + 1:i + 2] != "\n":
                word = (word or "") + text[i + 1:i + 2]
            i += 2
        elif c == "`" or text.startswith("$(", i):
            word, i = (word or "") + _SUB, substitution(i)
        elif c == "#" and word is None:
            while i < n and text[i] != "\n":
                i += 1
        elif c == ">" or text.startswith("&>", i):
            if word is not None and word.isdigit():
                word = None
            end_word()
            writes = True
            i += 2 if c == "&" else 1
            while text[i:i + 1] in (">", "|"):
                i += 1
            if text[i:i + 1] == "&":
                word, i = "&", i + 1
        elif text.startswith("<<", i):
            raise _Unclear("a heredoc")
        elif c == "<":
            end_word()
            i += 1
        elif c in ";&|\n()":
            end_command()
            i += 1
            if c == "(":
                depth += 1
            elif c == ")":
                if inside and not depth:
                    return out, i
                depth -= 1
        elif c.isspace():
            end_word()
            i += 1
        else:
            word, i = (word or "") + c, i + 1
    if inside:
        raise _Unclear("an open $(")
    end_command()
    return out, i


def _unwrap(words: Words) -> Words:
    """The command itself, without keywords, assignments and wrappers."""
    w = list(words)
    while w:
        head = w[0].rsplit("/", 1)[-1]
        if head in _KEYWORDS or _ASSIGN.match(w[0]):
            w = w[1:]
        elif head in ("timeout", "nice", "sudo", "env", "stdbuf", "xargs"):
            takes = {"timeout": "ks", "nice": "n", "sudo": "u", "xargs": "nIPLds"}.get(head, "")
            w = w[1:]
            while w and w[0].startswith("-"):
                w = w[2 if len(w[0]) == 2 and w[0][1] in takes else 1:]
            if head == "timeout":
                w = w[1:]
        else:
            break
    return w


# ------------------------------------------------------------ what only reads --

def _plain(args: Words) -> Words:
    return [a for a in args if not a.startswith("-")]


def _has(args: Words, *flags: str) -> bool:
    """Is one of these flags there: ``-o`` alone, joined (``-ro``) or with its
    value, ``--output`` with or without one?"""
    for a in args:
        for f in flags:
            if f.startswith("--") and a.startswith(f):
                return True
            if not f.startswith("--") and re.match(r"-[A-Za-z]*" + re.escape(f[1:]), a) and not a.startswith("--"):
                return True
    return False


def _find(args: Words) -> bool:
    i = 0
    while i < len(args):
        if args[i] in ("-exec", "-execdir"):
            end = next((j for j in range(i, len(args)) if args[j] in (";", "+")), len(args))
            if not _looks(args[i + 1:end]):
                return False
            i = end
        elif args[i].startswith(("-delete", "-ok", "-fprint", "-fls")):
            return False
        i += 1
    return True


def _sed(args: Words) -> bool:
    if any(re.match(r"-[a-zA-Z]*[if]|--(?:in-place|file)", a) for a in args):
        return False
    return not any(re.search(r"(?:^|[/;{}\d$!gpI])\s*[wWe]\s+\S|/[gpiI\d]*e[gpiI\d]*(?:$|;)|^\d*e$", a) for a in args)


def _awk(args: Words) -> bool:
    return not (_has(args, "-f", "-i") or any(re.search(r"system\s*\(|print[^;}]*>|\|\s*&?\s*\"", a) for a in args))


def _curl(args: Words) -> bool:
    """A page fetched to the screen. A body or a method is a send."""
    for i, a in enumerate(args):
        after = args[i + 1] if i + 1 < len(args) else ""
        if a.startswith("--"):
            name, _, value = a.partition("=")
            if name in ("--output", "--dump-header") and (value or after) in ("/dev/null", "-"):
                continue
            if name == "--request" and (value or after) in ("GET", "HEAD"):
                continue
            if name.startswith(("--output", "--dump-header", "--remote-", "--cookie-jar", "--config", "--upload-file",
                                "--data", "--form", "--json", "--request", "--url-query")):
                return False
            continue
        flag = re.match(r"-[sSfLkgivINqGa#046]*([A-Za-z])(.*)$", a)
        if flag:
            value = flag[2] or after
            if flag[1] in "OJKcTdF" or (flag[1] in "oD" and value not in ("/dev/null", "-")) or (
                    flag[1] == "X" and value not in ("GET", "HEAD")):
                return False
    return True


_GIT = frozenset("status log show diff rev-parse rev-list ls-files ls-tree ls-remote cat-file blame describe grep shortlog".split())


def _git(args: Words) -> bool:
    while args and args[0].startswith("-"):
        if args[0] not in ("-C", "--no-pager"):
            return False
        args = args[2 if args[0] == "-C" else 1:]
    if not args:
        return False
    sub, rest = args[0], args[1:]
    if sub in _GIT:
        return not _has(rest, "--output", "--open-files", "-O", "--upload-pack", "--ext-diff")
    if sub == "branch":
        return all(a in ("-a", "-r", "-v", "-vv", "-av", "-avv", "--all", "--remotes", "--list", "--show-current") for a in rest)
    if sub == "remote":
        return not _plain(rest) or rest[0] in ("show", "get-url")
    if sub in ("stash", "worktree"):
        return rest[:1] == ["list"]
    return sub == "tag" and not rest


def _docker(args: Words) -> bool:
    if args[:1] == ["compose"]:
        args = args[1:]
        while args and args[0].startswith("-"):
            args = args[1 if "=" in args[0] else 2:]
        return bool(args) and args[0] in ("ps", "logs", "config", "ls", "images", "top") and not _has(args, "--output", "-o")
    if not args:
        return False
    sub, rest = args[0], args[1:]
    if sub == "container" and rest[:1] in (["logs"], ["top"], ["stats"], ["port"], ["exec"]):
        sub, rest = rest[0], rest[1:]
    if sub == "exec":
        while rest and rest[0].startswith("-"):
            rest = rest[2 if rest[0] in ("-u", "-e", "-w", "--user", "--env", "--workdir", "--env-file") else 1:]
        return len(rest) > 1 and _looks(rest[1:])
    if sub in ("image", "container", "volume", "network", "context", "system"):
        return rest[:1] in (["ls"], ["list"], ["inspect"], ["df"], ["history"])
    return sub in ("ps", "images", "logs", "inspect", "stats", "top", "port", "version", "info", "diff", "history")


def _gh(args: Words) -> bool:
    if args[:1] == ["api"]:
        get = any(a in ("-XGET", "--method=GET") or (a in ("-X", "--method") and args[i + 1:i + 2] == ["GET"])
                  for i, a in enumerate(args))
        return get or not _has(args, "-X", "-f", "-F", "--method", "--field", "--raw-field", "--input")
    return len(args) > 1 and args[1] in ("list", "view", "status", "diff", "checks")


def _shell(args: Words) -> bool:
    """``sh -c '…'``: what it is told to run."""
    return len(args) > 1 and bool(re.fullmatch(r"-[lex]*c", args[0])) and only_looks(args[1])


def _systemctl(args: Words) -> bool:
    first = (_plain(args) or [""])[0]
    return first in ("status", "show", "cat") or first.startswith(("is-", "list-"))


_CHECKS: Dict[str, Callable[[Words], bool]] = {
    "find": _find, "sed": _sed, "awk": _awk, "gawk": _awk, "mawk": _awk, "curl": _curl, "git": _git, "docker": _docker,
    "gh": _gh, "sh": _shell, "bash": _shell, "zsh": _shell, "systemctl": _systemctl,
    "ssh": lambda a: _remote(a) is not None,
    "rg": lambda a: not _has(a, "--pre"),
    "sort": lambda a: not _has(a, "-o", "--output"),
    "uniq": lambda a: len(_plain(a)) < 2,
    "tree": lambda a: not _has(a, "-o"),
    "xxd": lambda a: not _has(a, "-r") and len(_plain(a)) < 2,
    "date": lambda a: not _has(a, "-s", "--set") and all(p.startswith("+") or not p.isdigit() for p in _plain(a)),
    "hostname": lambda a: not _plain(a) and not _has(a, "-F", "-b"),
    "top": lambda a: _has(a, "-b"),
    "ip": lambda a: not set(a) & {"add", "del", "delete", "set", "flush", "change", "replace", "append", "exec", "restore"},
    "journalctl": lambda a: not _has(a, "--vacuum", "--rotate", "--flush", "--sync", "--relinquish", "--setup"),
    "dmesg": lambda a: not _has(a, "-c", "-C", "-D", "-E", "-n", "--clear", "--read-clear", "--console"),
    "tar": lambda a: bool(a) and bool(re.fullmatch(r"-?[zjJvf]*t[zjJvf]*", a[0])),
    "mullvad": lambda a: a[:1] == ["status"],
    "tailscale": lambda a: a[:1] == ["status"],
}


def _looks(words: Words) -> bool:
    w = _unwrap(words)
    if not w:
        return True
    head = w[0].rsplit("/", 1)[-1]
    return head in _READERS or (head in _CHECKS and _CHECKS[head](w[1:]))


def only_looks(text: str) -> bool:
    """Does everything in this command line only read?"""
    try:
        return all(map(_looks, _parse(text)[0]))
    except _Unclear:
        return False


# ------------------------------------------------------------ ssh itself --

def _options(args: Words) -> Optional[Words]:
    """``args`` past ssh's own options; None when one of them does more than
    say how to connect (a tunnel, a command of its own)."""
    while args and args[0].startswith("-") and args[0] != "--":
        flag = re.fullmatch(r"-([46AaCgKknqTtVvXxYy]*)(?:([BbceFIilmoPp])(.*))?", args[0], re.S)
        if not flag:
            return None
        value = flag[3] or (args[1] if flag[2] and len(args) > 1 else "")
        if flag[2] == "o" and "command" in value.lower():
            return None
        args = args[2 if flag[2] and not flag[3] else 1:]
    return args


def _remote(args: Words) -> Optional[str]:
    """What an ``ssh`` with these words runs there, when that only looks."""
    rest = _options(args)
    if not rest or rest[0] == "--":
        return None
    rest = _options(rest[1:])
    text = " ".join(rest[1:] if rest and rest[0] == "--" else rest or [])
    return text if text.strip() and only_looks(text) else None


def ssh_only_looks(text: str) -> bool:
    """True when every ``ssh`` in this command line (or script) runs something
    that only reads there. What the rest of the line does here is not asked."""
    mentions = len(SSH.findall(text))
    if not mentions:
        return True
    try:
        commands = _parse(text)[0]
    except _Unclear:
        return False
    seen = 0
    for words in commands:
        w = _unwrap(words)
        if w and w[0].rsplit("/", 1)[-1] == "ssh":
            there = _remote(w[1:])
            if there is None:
                return False
            seen += 1 + len(SSH.findall(there))
    return seen >= mentions  # one said some other way (in a string, a loop's list) is not followed
