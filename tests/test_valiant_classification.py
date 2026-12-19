import unittest
from pathlib import Path
import yaml
from tracker_scanner import filter_group_source_members


class ValiantClassificationTests(unittest.TestCase):
    def test_admin_keeps_original_group_and_only_valiant_staff(self):
        config = yaml.safe_load((Path(__file__).resolve().parent.parent / 'config/trackers.yaml').read_text())
        admin = next(t for t in config['trackers'] if t['id'] == 'admin')
        self.assertEqual(admin['groupId'], 1200769)
        source = next(s for s in admin['groupSources'] if s['groupId'] == 3055661)
        members = [{'userId': i, 'rank': rank, 'role': role} for i, rank, role in (
            (1, 4, 'Roblox Staff'), (2, 1, 'Valiant Tester'), (3, 5, 'Moderator'),
            (4, 254, 'Manager'), (5, 255, 'QA Team'))]
        self.assertEqual(filter_group_source_members(members, source), [members[0]])

    def test_review_covers_all_nonstaff_snapshot_members(self):
        root = Path(__file__).resolve().parent.parent / 'docs/audits'
        audit = [line for line in (root / 'valiant-classification.md').read_text().splitlines()
                 if line.startswith('| [')]
        review = [line for line in (root / 'valiant-manual-review.md').read_text().splitlines()
                  if line.startswith('| [')]
        expected = {line.split(' | ')[1] for line in audit if line.split(' | ')[2] != 'Roblox Staff'}
        actual = {line.split(' | ')[1] for line in review}
        self.assertEqual(len(audit), 80)
        self.assertEqual(len(review), 77)
        self.assertEqual(actual, expected)
        self.assertIn('180358286', actual)
