"""Standard-library tests; no MATLAB, cluster or scientific files required."""
import ast
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import grid
import node_campaign as node


class PackedCampaignTests(unittest.TestCase):
    def test_python36_syntax(self):
        # feature_version is only available in newer Python; ordinary parse is
        # sufficient when these tests themselves run on the cluster's 3.6.
        import sys
        for path in Path(__file__).parent.glob('*.py'):
            kwargs={'feature_version':(3,6)} if sys.version_info >= (3,8) else {}
            ast.parse(path.read_text(encoding='utf-8'),filename=str(path),**kwargs)

    def test_unique_ids(self):
        self.assertEqual(node.parse_ids('45,46,54'),[45,46,54])
        for bad in ['0','82','2,2','1,,2']:
            with self.assertRaises(ValueError): node.parse_ids(bad)

    def test_packed_memory_budget(self):
        node.validate_packing(24,1,6,24,1,180*1024)
        node.validate_packing(34,1,4,34,1,180*1024)
        with self.assertRaises(ValueError): node.validate_packing(24,1,12,24,1,180*1024)
        with self.assertRaises(ValueError): node.validate_packing(25,1,6,24,1,180*1024)
        with self.assertRaises(ValueError): node.validate_packing(24,4,6,24,1,180*1024)

    def test_resource_report_parsing(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'usage'
            path.write_text('User time (seconds): 10.25\nSystem time (seconds): 1.5\n'
                            'Percent of CPU this job got: 97%\nMaximum resident set size (kbytes): 123456\n')
            usage=node.read_resources(path)
            self.assertEqual(usage['user_cpu_seconds'],10.25)
            self.assertEqual(usage['cpu_percent'],97)
            self.assertEqual(usage['max_rss_kib'],123456)

    def test_selection_of_current_campaign(self):
        complete=set(range(1,45)) | {53,61,81}
        rows=[{'id':i} for i in range(1,82)]
        with patch.object(node,'progress',side_effect=lambda root,row:
                          (12,'complete') if row['id'] in complete else (0,'pending')):
            selected=node.select(rows,Path('/unused'),'remaining')
            self.assertEqual(len(selected),34)
            self.assertEqual(selected[:12],[45,46,47,48,49,50,51,52,54,55,56,57])
            self.assertFalse(complete.intersection(selected))

    def test_engine_must_match_old_revision(self):
        def fake_git(*args):
            if args==('rev-parse','HEAD'): return 'current'
            if '--verify' in args: return 'old'
            return 'same-blob'
        with patch.object(node,'git',side_effect=fake_git):
            self.assertEqual(node.compatible_engine('old'),('current','old'))
        def changed_git(*args):
            if args[-1]=='old:runSim4quart.m': return 'different'
            return fake_git(*args)
        with patch.object(node,'git',side_effect=changed_git):
            with self.assertRaises(ValueError): node.compatible_engine('old')

    def test_corrupt_size_fails_status(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            hour=root/'points'/'045'/'hour_01'
            hour.mkdir(parents=True)
            for name in ['recordings','checkpoint']:
                (hour/(name+'.mat')).write_bytes(b'123')
            meta={'hour':1,'input_sha256':'test','seconds_completed':3600,
                  'stop_reason':'completed','recordings_bytes':3,'checkpoint_bytes':3}
            (hour/'metadata.json').write_text(json.dumps(meta))
            self.assertEqual(grid.progress(root,{'id':45,'sha256':'test'}),(1,'pending'))
            (hour/'recordings.mat').write_bytes(b'12')
            with self.assertRaises(ValueError): grid.progress(root,{'id':45,'sha256':'test'})

    def test_audit_worker_keeps_production_configuration_untouched(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            point=root/'points'/'045'; point.mkdir(parents=True)
            config=point/'packed_execution.json'; config.write_text('existing')
            # Linux fcntl is required to exercise the worker itself; Windows
            # still executes syntax, selection, compatibility and corruption tests.
            import importlib.util
            if importlib.util.find_spec('fcntl') is None:
                self.skipTest('fcntl only exists on the cluster/Linux')
            (root/'locks').mkdir(); logs=root/'logs'; logs.mkdir()
            source=root/'input.mat'; source.write_bytes(b'input')
            from argparse import Namespace
            args=Namespace(run=root,action='audit',threads=4,target=1,extras=1,step_memory_gb=12)
            row={'id':45,'input':str(source),'sha256':grid.sha256(source)}
            with patch.object(node,'inside',side_effect=lambda p,r:p), \
                    patch.object(node.subprocess,'call',return_value=0) as call:
                result=node.worker(row,args,logs,'new','old')
                self.assertEqual(result['exit_code'],0)
                self.assertIn('audit_saved_point',call.call_args[0][0][-1])
                self.assertIn('--mem=12G',call.call_args[0][0])
                self.assertIn('/usr/bin/time',call.call_args[0][0])
                self.assertEqual(config.read_text(),'existing')


if __name__=='__main__':
    unittest.main()
