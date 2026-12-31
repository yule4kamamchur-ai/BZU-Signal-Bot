import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from zenalgo_owner_publish import FILES,REF,FIXTURE_MARKER,LocalGitTransport,PublicationHold,publish_fixture

class OwnerPublication(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.repo=self.root/"repo";self.remote=self.root/"remote.git"
        self.repo.mkdir();self.ledger=self.root/"ledger";self.ledger.mkdir()
        self.git("init","-q",str(self.repo));self.git("init","-q","--bare",str(self.remote))
        self.git("-C",str(self.repo),"-c","user.name=fixture","-c","user.email=fixture@example.invalid",
                 "commit","--allow-empty","-qm","baseline")
        self.parent=self.git("-C",str(self.repo),"rev-parse","HEAD").strip()
        self.git("-C",str(self.repo),"push","-q",str(self.remote),f"{self.parent}:{REF}")
        (self.ledger/"parent").write_text(self.parent+"\n")
        for i,name in enumerate(FILES):(self.ledger/name).write_text(json.dumps({"n":i}))
        (self.root/".moon-owner-fixture").write_text(FIXTURE_MARKER)
        self.transport=LocalGitTransport(self.repo,self.remote,fixture_root=self.root)
    def git(self,*args):
        return subprocess.check_output(["git",*args],stderr=subprocess.STDOUT,text=True)
    def publish(self):
        return publish_fixture(self.ledger,self.transport,allow_local_fixture=True)
    def test_default_no_action_and_exact_child(self):
        with self.assertRaisesRegex(PublicationHold,"LOCAL_FIXTURE_ONLY"):
            publish_fixture(self.ledger,self.transport)
        self.assertEqual(self.transport.head(),self.parent)
        result=self.publish()
        self.assertEqual(result["child"],self.transport.head())
        self.assertEqual((self.ledger/"parent").read_text().strip(),result["child"])
        self.assertFalse((self.ledger/".owner_pending_publication.json").exists())
        self.assertEqual(self.git("-C",str(self.repo),"rev-list","--parents","-n","1",result["child"]).split(),[result["child"],self.parent])
    def test_lost_ack_reuses_same_commit(self):
        push=self.transport.push
        def lost_ack(parent,child):
            push(parent,child);raise PublicationHold("SIMULATED_LOST_ACK")
        with patch.object(self.transport,"push",side_effect=lost_ack):
            with self.assertRaisesRegex(PublicationHold,"SIMULATED_LOST_ACK"):self.publish()
        pending=json.loads((self.ledger/".owner_pending_publication.json").read_text())
        self.assertEqual(self.transport.head(),pending["child"])
        self.assertEqual((self.ledger/"parent").read_text().strip(),self.parent)
        with patch.object(self.transport,"push",side_effect=AssertionError("second push")):
            result=self.publish()
        self.assertEqual(result["child"],pending["child"])
    def test_retry_after_completed_cleanup_is_idempotent(self):
        result=self.publish()
        with patch.object(self.transport,"push",side_effect=AssertionError("duplicate push")):
            self.assertEqual(self.publish(),result)
        self.assertFalse((self.ledger/".owner_pending_publication.json").exists())
        # The next distinct generation can be published from the acknowledged parent.
        (self.ledger/FILES[0]).write_text('{"next":true}')
        second=self.publish()
        self.assertEqual(second["parent"],result["child"])
        self.assertNotEqual(second["child"],result["child"])
    def test_private_fixture_root_and_rewrite_network_denial(self):
        (self.root/".moon-owner-fixture").unlink()
        with self.assertRaisesRegex(PublicationHold,"PRIVATE_FIXTURE_REQUIRED"):
            LocalGitTransport(self.repo,self.remote,fixture_root=self.root)
        (self.root/".moon-owner-fixture").write_text(FIXTURE_MARKER)
        self.git("-C",str(self.repo),"config","url.https://invalid.example.invalid/.insteadOf",str(self.remote))
        with self.assertRaisesRegex(PublicationHold,"GIT_URL_REWRITE"):self.publish()
        self.assertEqual(self.transport.head(),self.parent)
    def test_no_local_redirect_or_gitdir_symlink(self):
        alternate=self.root/"alternate.git"
        self.git("init","-q","--bare",str(alternate))
        self.git("-C",str(self.repo),"push","-q",str(alternate),f"{self.parent}:{REF}")
        self.git("-C",str(self.repo),"config",f"url.{alternate}.pushInsteadOf",str(self.remote))
        with self.assertRaisesRegex(PublicationHold,"GIT_URL_REWRITE"):self.publish()
        self.assertEqual(self.git("--git-dir",str(alternate),"rev-parse",REF).strip(),self.parent)
        self.assertEqual(self.transport.head(),self.parent)
        fake=self.root/"fake";fake.mkdir();(fake/".git").symlink_to(self.repo/".git",target_is_directory=True)
        with self.assertRaisesRegex(PublicationHold,"LOCAL_GIT_DIR_REQUIRED"):
            LocalGitTransport(fake,self.remote,fixture_root=self.root)
    def test_reject_symlink_input(self):
        path=self.ledger/FILES[0];path.unlink()
        path.symlink_to(self.ledger/"parent")
        with self.assertRaisesRegex(PublicationHold,"NONREGULAR_FIXTURE_FILE"):self.publish()
        self.assertEqual(self.transport.head(),self.parent)
    def test_different_payload_cannot_replace_pending(self):
        with patch.object(self.transport,"push",side_effect=PublicationHold("OFFLINE")):
            with self.assertRaisesRegex(PublicationHold,"OFFLINE"):self.publish()
        (self.ledger/FILES[0]).write_text("{}")
        with self.assertRaisesRegex(PublicationHold,"PENDING_GENERATION_MISMATCH"):self.publish()
        self.assertEqual(self.transport.head(),self.parent)
    def test_competing_direct_child_lease(self):
        original=self.transport.push
        def race(parent,child):
            other=self.transport.build(parent,{name:b'{"other":true}' for name in FILES})
            original(parent,other)
            original(parent,child)
        with patch.object(self.transport,"push",side_effect=race):
            with self.assertRaisesRegex(PublicationHold,"GIT_HOLD"):self.publish()
        self.assertNotEqual(self.transport.head(),self.parent)
        with self.assertRaisesRegex(PublicationHold,"REMOTE_PARENT_CHANGED"):self.publish()
        self.assertEqual((self.ledger/"parent").read_text().strip(),self.parent)

if __name__=="__main__":unittest.main()
