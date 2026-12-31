"""CORE10.1 optional single-owner publication contract.

No background worker, no network and no production wiring. The concrete Git
transport deliberately accepts only an existing local bare fixture repository.
A hosted transport requires separate approval and credential/lease review.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import stat
import tempfile

REF = "refs/heads/zenalgo-state"
FILES = ("zenalgo_state.json", "multi_scanner_state.json", "multi_scanner_events.json")
SHA = re.compile(r"[0-9a-f]{40}\Z")
FIXTURE_MARKER = "MOON_LOCAL_GIT_FIXTURE_V1\n"


class PublicationHold(RuntimeError):
    """Do not retry with a different parent or overwrite history."""


def _sha(value):
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise PublicationHold("INVALID_SHA")
    return value


def _atomic(path, text):
    """Atomic durable local record; parent must already exist."""
    path = Path(path)
    fd, name = tempfile.mkstemp(prefix=path.name+".", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def _digest(payloads):
    return hashlib.sha256(json.dumps({name: hashlib.sha256(payloads[name]).hexdigest() for name in FILES},
                                     sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class LocalGitTransport:
    """Actual Git commit-tree and exact ref CAS, only in an isolated local fixture."""

    def __init__(self, checkout, fixture_remote, *, fixture_root):
        self.fixture_root=Path(fixture_root).resolve(strict=True)
        self.checkout=Path(checkout).resolve(strict=True)
        self.remote=Path(fixture_remote).resolve(strict=True)
        marker=self.fixture_root/".moon-owner-fixture"
        if (not self.fixture_root.is_dir() or stat.S_IMODE(self.fixture_root.stat().st_mode)&0o077
            or marker.is_symlink() or not marker.is_file() or marker.read_text()!=FIXTURE_MARKER
            or not self.checkout.is_relative_to(self.fixture_root)
            or not self.remote.is_relative_to(self.fixture_root) or self.checkout==self.remote):
            raise PublicationHold("PRIVATE_FIXTURE_REQUIRED")
        if (not self.remote.is_dir()
            or self._git(["--git-dir",str(self.remote),"rev-parse","--is-bare-repository"]).strip()!=b"true"):
            raise PublicationHold("LOCAL_BARE_FIXTURE_REQUIRED")
        self._assert_checkout()

    def _assert_checkout(self):
        dotgit=self.checkout/".git"
        if dotgit.is_symlink() or not dotgit.is_dir():
            raise PublicationHold("LOCAL_GIT_DIR_REQUIRED")
        if (Path(self._git(["rev-parse","--show-toplevel"]).decode().strip()).resolve()!=self.checkout
            or Path(self._git(["rev-parse","--absolute-git-dir"]).decode().strip()).resolve()!=dotgit
            or Path(self._git(["rev-parse","--path-format=absolute","--git-common-dir"]).decode().strip()).resolve()!=dotgit):
            raise PublicationHold("LOCAL_CHECKOUT_REQUIRED")
        # Even file:// URL rewriting must not redirect our exact fixture target.
        keys=self._git(["config","--null","--list","--includes"]).decode().split("\0")
        if any(re.match(r"^url\..*\.(insteadof|pushinsteadof)$",key.split("\n",1)[0],re.I)
               for key in keys if key):
            raise PublicationHold("GIT_URL_REWRITE")

    def _git(self, args, data=None):
        try:
            env={k:v for k,v in os.environ.items() if not k.startswith("GIT_")}
            env.update(GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL="/dev/null",
                       GIT_ALLOW_PROTOCOL="file",GIT_TERMINAL_PROMPT="0",GIT_NO_LAZY_FETCH="1")
            return subprocess.run(["git","-c","protocol.allow=never","-c","protocol.file.allow=always",
                                   "-c","core.hooksPath=/dev/null",*args],cwd=self.checkout,input=data,
                                  stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                                  check=True,timeout=10,env=env).stdout
        except (subprocess.SubprocessError,OSError) as exc:
            raise PublicationHold("GIT_HOLD") from exc

    def head(self):
        line=self._git(["--git-dir",str(self.remote),"rev-parse",REF]).decode().strip()
        return _sha(line)

    def build(self, parent, payloads):
        parent=_sha(parent)
        tree_rows=[]
        for name in FILES:
            blob=_sha(self._git(["hash-object","-w","--stdin"],payloads[name]).decode().strip())
            tree_rows.append(f"100644 blob {blob}\t{name}\n")
        tree=_sha(self._git(["mktree"],"".join(tree_rows).encode()).decode().strip())
        result=self._git(["-c","user.name=MOON owner fixture","-c","user.email=fixture@example.invalid",
                          "commit-tree",tree,"-p",parent,"-m","MOON owner fixture [skip ci]"])
        return _sha(result.decode().strip())

    def verify(self, parent, child, payloads):
        parent,child=_sha(parent),_sha(child)
        parents=self._git(["rev-list","--parents","-n","1",child]).decode().split()
        if parents!=[child,parent]:
            raise PublicationHold("NOT_DIRECT_CHILD")
        names=self._git(["ls-tree","--name-only",child]).decode().splitlines()
        if sorted(names)!=sorted(FILES):
            raise PublicationHold("UNEXPECTED_TREE")
        for name in FILES:
            if self._git(["show",child+":"+name])!=payloads[name]:
                raise PublicationHold("PAYLOAD_MISMATCH")

    def push(self,parent,child):
        """Exact lease; direct-child proof precedes push, no unrelated branch."""
        self._assert_checkout()
        parent,child=_sha(parent),_sha(child)
        if self._git(["rev-list","--parents","-n","1",child]).decode().split()!=[child,parent]:
            raise PublicationHold("NOT_DIRECT_CHILD")
        # This is a fast-forward direct child of exactly the expected SHA.
        # The explicit lease rejects even a concurrent rewind of the target ref.
        self._git(["push",f"--force-with-lease={REF}:{parent}",str(self.remote),f"{child}:{REF}"])


def publish_fixture(root, transport, *, allow_local_fixture=False):
    """Recover or apply one already prepared snapshot; never create a second owner.

    Caller holds the native cycle lock. This separate publication lock prevents
    concurrent local publishers but does not grant trading ownership. Parent and
    receipt survive an ambiguous acknowledgement. No state/history edits.
    """
    if allow_local_fixture is not True or type(transport) is not LocalGitTransport:
        raise PublicationHold("LOCAL_FIXTURE_ONLY")
    root=Path(root).resolve(strict=True)
    if not root.is_relative_to(transport.fixture_root) or root in (transport.checkout,transport.remote):
        raise PublicationHold("PRIVATE_FIXTURE_REQUIRED")
    lock_path=root/".owner_publish.lock"
    parent_path=root/"parent"
    pending_path=root/".owner_pending_publication.json"
    done_path=root/".owner_completed_publication.json"
    for path in (lock_path,parent_path,pending_path,done_path,*(root/name for name in FILES)):
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise PublicationHold("NONREGULAR_FIXTURE_FILE")
    with lock_path.open("a+b") as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise PublicationHold("PUBLICATION_OWNER_BUSY") from exc
        parent=_sha(parent_path.read_text().strip())
        payloads={name:(root/name).read_bytes() for name in FILES}
        digest=_digest(payloads)
        if pending_path.exists():
            try:
                receipt=json.loads(pending_path.read_text())
                expected=_sha(receipt["parent"]);child=_sha(receipt["child"])
                if receipt["digest"]!=digest or parent not in (expected,child):
                    raise PublicationHold("PENDING_GENERATION_MISMATCH")
            except (ValueError,TypeError,KeyError) as exc:
                raise PublicationHold("INVALID_PENDING_RECEIPT") from exc
            transport.verify(expected,child,payloads)
        else:
            # The caller can lose the return *after* acknowledgement and
            # pending cleanup. An identical completed generation is a no-op.
            if done_path.exists():
                try:
                    done=json.loads(done_path.read_text())
                    dp,dc=_sha(done["parent"]),_sha(done["child"])
                    if done.get("digest")==digest:
                        if parent!=dc or transport.head()!=dc:
                            raise PublicationHold("COMPLETED_GENERATION_MOVED")
                        transport.verify(dp,dc,payloads)
                        return {"status":"ACKNOWLEDGED_LOCAL_FIXTURE","parent":dp,"child":dc,"digest":digest}
                except (ValueError,TypeError,KeyError) as exc:
                    raise PublicationHold("INVALID_COMPLETED_RECEIPT") from exc
            expected=parent
            if transport.head()!=expected:
                raise PublicationHold("REMOTE_PARENT_CHANGED")
            child=transport.build(expected,payloads)
            transport.verify(expected,child,payloads)
            _atomic(pending_path,json.dumps({"parent":expected,"child":child,"digest":digest},sort_keys=True)+"\n")
        head=transport.head()
        if head==expected and parent==expected:
            transport.push(expected,child)
            head=transport.head()
        if head!=child:
            raise PublicationHold("REMOTE_PARENT_CHANGED")
        _atomic(parent_path,child+"\n")
        _atomic(done_path,json.dumps({"parent":expected,"child":child,"digest":digest},sort_keys=True)+"\n")
        pending_path.unlink()
        # A crash after parent replacement but before receipt deletion is safe:
        # next invocation verifies the same child and cleans the receipt.
        return {"status":"ACKNOWLEDGED_LOCAL_FIXTURE","parent":expected,"child":child,"digest":digest}
