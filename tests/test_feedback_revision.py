"""#329: a late acknowledgement of reply A must not mark a newer reply B as read."""
from tests import test_unit as tu
from vps2vpn import db, feedback


class FeedbackReplyRevision(tu.Base):
    def setUp(self):
        super().setUp()
        self.uid = db.add_user('fb')
        self.fid = feedback.add(db.user(self.uid), {'text': 'it is slow', 'client': {'version': '1.0.40', 'platform': 'windows'}})

    def test_late_ack_of_an_older_reply_keeps_the_new_one_unread(self):
        feedback.admin_act(self.fid, 'answer', 'A')
        a = next(r for r in feedback.for_member(self.uid, mark_seen=False) if r['id'] == self.fid)
        feedback.admin_act(self.fid, 'answer', 'B')               # same second: still a later version
        b = next(r for r in feedback.for_member(self.uid, mark_seen=False) if r['id'] == self.fid)
        self.assertGreater(b['answered_at'], a['answered_at'])
        self.assertEqual(feedback.mark_seen(self.uid, [{'id': self.fid, 'answered_at': a['answered_at']}]), 0)
        self.assertGreaterEqual(feedback.unread(self.uid), 1)
        self.assertEqual(feedback.mark_seen(self.uid, [{'id': self.fid, 'answered_at': b['answered_at']}]), 1)
        self.assertEqual(feedback.mark_seen(self.uid, [{'id': self.fid, 'answered_at': b['answered_at']}]), 0)

    def test_plain_ids_from_older_apps_still_work_and_junk_is_ignored(self):
        feedback.admin_act(self.fid, 'answer', 'A')
        self.assertEqual(feedback.mark_seen(self.uid, [{'id': self.fid}, {'id': True, 'answered_at': 1}, 'x']), 0)
        self.assertEqual(feedback.mark_seen(self.uid, [self.fid]), 1)
