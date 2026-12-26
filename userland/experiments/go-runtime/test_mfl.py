# SPDX-License-Identifier: BSD-2-Clause
import hashlib,importlib.util,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('mfl_build',HERE/'mfl/build.py')
mfl=importlib.util.module_from_spec(spec);spec.loader.exec_module(mfl)
class SourceControls(unittest.TestCase):
 def test_missing_changed_sources_reject_before_selection(self):
  names=json.loads((HERE/'mfl/sources.json').read_text())['files']
  for name in names:
   with self.subTest(source=name),tempfile.TemporaryDirectory() as d:
    root=Path(d);path=root/name;path.parent.mkdir(parents=True,exist_ok=True)
    pins={'files':{name:hashlib.sha256(b'pinned input').hexdigest()}}
    with patch.object(mfl.json,'loads',return_value=pins):
     with self.assertRaises(FileNotFoundError):mfl.selected(root)
     path.write_bytes(b'changed input')
     with self.assertRaisesRegex(ValueError,'mismatched source'):mfl.selected(root)
 def test_ambiguous_source_selection_rejects(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);p=root/'modules/FvwmMFL/FvwmMFL.c';p.parent.mkdir(parents=True)
   p.write_text('struct event_flag { struct event_flag {')
   with patch.object(mfl.json,'loads',return_value={'files':{}}):
    with self.assertRaisesRegex(ValueError,'ambiguous source span'):mfl.selected(root)
