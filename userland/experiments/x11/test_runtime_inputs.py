# SPDX-License-Identifier: BSD-2-Clause
"""All externally compiled adapter inputs must be verified before use."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
spec=importlib.util.spec_from_file_location('server',Path(__file__).with_name('server.py'))
server=importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)
class Inputs(unittest.TestCase):
    def test_every_required_file_is_mandatory(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            files={name:hashlib.sha256(b'fixture').hexdigest() for name in server.ADAPTER_FILES}
            for name in files:
                p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'fixture')
            manifest=root/'manifest.json'
            for omitted in list(files)+[None]:
                selected={k:v for k,v in files.items() if k!=omitted}
                manifest.write_text(json.dumps({'root':str(root),'files':selected}))
                pin=hashlib.sha256(manifest.read_bytes()).hexdigest()
                if omitted:
                    with self.assertRaisesRegex(ValueError,'incomplete adapter manifest'):
                        server.adapter_inputs(manifest,pin)
                else:
                    server.adapter_inputs(manifest,pin)

    def test_large_runtime_tls_is_refused(self):
        import struct
        with tempfile.TemporaryDirectory() as directory:
            image=Path(directory)/'image'
            data=bytearray(120)
            struct.pack_into('<Q',data,32,64)
            struct.pack_into('<H',data,56,1)
            struct.pack_into('<II6Q',data,64,7,4,0,0,0,4,392,8)
            image.write_bytes(data)
            with self.assertRaisesRegex(ValueError,'TLS exceeds'):
                server.inspect_runtime_tls(image)
            struct.pack_into('<Q',data,64+40,8)
            image.write_bytes(data)
            server.inspect_runtime_tls(image)


    def test_display_requires_both_existing_profiles(self):
        for devices, modules in [(False, False), (True, False), (False, True)]:
            with self.assertRaisesRegex(ValueError, 'display service requires|modules require'):
                server.build(Path('/unused'), Path('/unused'), devices=devices,
                             modules=modules, display_service=True)
