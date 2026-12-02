"""Invite-tree bookkeeping, admin bulk actions and the request queue (issues #279-#330)."""
import json
import time
import unittest
from unittest import mock

from tests import test_unit as tu
from vps2vpn import db, members


def mk(name, quota=0, **kv):
    uid = db.add_user(name, quota)
    if kv:
        db.update_user(uid, **kv)
    return db.user(uid)


class WideTree(tu.Base):
    def test_wide_tree_updates_every_shared_descendant_once(self):
        # #330 / #321: the walk used list.pop(0); the result must stay the same with the O(1) queue.
        root = mk('root', 1000)
        kids = [mk('kid-%03d' % i, 1, invited_by=root['id'], invite_deduct=1)['id'] for i in range(300)]
        free = mk('free', 1, invited_by=root['id'], invite_deduct=0)['id']      # not carved: not followed
        grand = mk('grand', 1, invited_by=kids[-1], invite_deduct=1)['id']
        db.update_user(root['id'], invited_by=grand, invite_deduct=1)          # a damaged chain that loops back
        calls = []
        real = db.update_user
        with mock.patch.object(db, 'update_user', side_effect=lambda uid, **kv: (calls.append(uid), real(uid, **kv))):
            updated = members.propagate_lifetime(root['id'], 2000000000)
        self.assertEqual(sorted(updated), sorted(kids + [grand]))
        self.assertEqual(sorted(calls), sorted(kids + [grand]))
        self.assertEqual(db.user(kids[0])['expire_at'], 2000000000)
        self.assertEqual(db.user(free)['expire_at'], 0)


if __name__ == '__main__':
    unittest.main()
