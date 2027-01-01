# SPDX-License-Identifier: BSD-2-Clause
"""Closed ACTIVE label admission for the separately reviewed #527 copy."""
import importlib
from pathlib import Path
import sys
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
engine = importlib.import_module('r1_openzfs_engine')


class RescueRecoveryEngine(unittest.TestCase):
    def test_exact_recovery_context(self):
        ordinary = (ROOT / 'user/storage/openzfs-volume/namespace-label.inc').read_text()
        from fs_launch import labels
        ordinary = labels(ordinary)
        recovery = engine.recovery_labels(ordinary)
        self.assertIn('state != POOL_STATE_ACTIVE ||', recovery)
        self.assertIn('txg != 810 ||', recovery)
        self.assertEqual(recovery.replace('state != POOL_STATE_ACTIVE ||', 'state != POOL_STATE_EXPORTED ||').replace('txg != 810 ||', 'txg < 782 ||'), ordinary)
        for changed in (ordinary.replace('txg < 782', 'txg < 783'),
                        ordinary.replace('state != POOL_STATE_EXPORTED', 'state != POOL_STATE_ACTIVE'),
                        ordinary + ordinary):
            with self.assertRaises(ValueError):
                engine.recovery_labels(changed)

    def test_actual_label_validator_rejects_other_states_and_transactions(self):
        from fs_launch import labels
        ordinary = labels((ROOT / 'user/storage/openzfs-volume/namespace-label.inc').read_text())
        cc = shutil.which('cc')
        self.assertIsNotNone(cc)
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            for recovery in (False, True):
                source = engine.recovery_labels(ordinary) if recovery else ordinary
                validator = source[source.index('static int aether_label_validate'):source.index('int aether_pool_label_config')]
                keys = sorted(set(re.findall(r'ZPOOL_CONFIG_[A-Z0-9_]+', validator)))
                defines = '\n'.join('#define ' + key + ' "' + key + '"' for key in keys)
                prefix = r'''#include <stdint.h>
#include <string.h>
#include <errno.h>
#define POOL_STATE_ACTIVE 0
#define POOL_STATE_EXPORTED 1
#define SPA_VERSION_FEATURES 5000
#define VDEV_TYPE_FILE "file"
#define DATA_TYPE_BOOLEAN 1
typedef struct { int kind; } nvlist_t;
typedef struct { int kind; } nvpair_t;
static uint64_t state, txg, foreign;
static nvlist_t leaf = {1}, features = {2};
static nvpair_t pair[2] = {{0}, {1}};
static int nvlist_lookup_uint64(nvlist_t *list, const char *key, uint64_t *out) {
    (void)list;
    if (!strcmp(key, "ZPOOL_CONFIG_GUID")) *out = UINT64_C(7901585125367293011) + foreign;
    else if (!strcmp(key, "ZPOOL_CONFIG_POOL_GUID")) *out = UINT64_C(4253333510760776491);
    else if (!strcmp(key, "ZPOOL_CONFIG_TOP_GUID")) *out = UINT64_C(7901585125367293011);
    else if (!strcmp(key, "ZPOOL_CONFIG_POOL_STATE")) *out = state;
    else if (!strcmp(key, "ZPOOL_CONFIG_POOL_TXG")) *out = txg;
    else if (!strcmp(key, "ZPOOL_CONFIG_VERSION")) *out = SPA_VERSION_FEATURES;
    else if (!strcmp(key, "ZPOOL_CONFIG_VDEV_CHILDREN")) *out = 1;
    else if (!strcmp(key, "ZPOOL_CONFIG_ASHIFT")) *out = 9;
    else if (!strcmp(key, "ZPOOL_CONFIG_ID") || !strcmp(key, "ZPOOL_CONFIG_IS_LOG")) *out = 0;
    else return EINVAL;
    return 0;
}
static int nvlist_lookup_string(nvlist_t *list, const char *key, const char **out) {
    (void)list;
    if (!strcmp(key, "ZPOOL_CONFIG_POOL_NAME")) *out = "testpool_zstd";
    else if (!strcmp(key, "ZPOOL_CONFIG_TYPE")) *out = VDEV_TYPE_FILE;
    else return EINVAL;
    return 0;
}
static int nvlist_lookup_nvlist(nvlist_t *list, const char *key, nvlist_t **out) {
    (void)list;
    if (!strcmp(key, "ZPOOL_CONFIG_VDEV_TREE")) *out = &leaf;
    else if (!strcmp(key, "ZPOOL_CONFIG_FEATURES_FOR_READ")) *out = &features;
    else return EINVAL;
    return 0;
}
static int nvlist_exists(nvlist_t *list, const char *key) { (void)list; (void)key; return 0; }
static nvpair_t *nvlist_next_nvpair(nvlist_t *list, nvpair_t *item) { (void)list; return item == NULL ? &pair[0] : item == &pair[0] ? &pair[1] : NULL; }
static int nvpair_type(nvpair_t *item) { (void)item; return DATA_TYPE_BOOLEAN; }
static const char *nvpair_name(nvpair_t *item) { return item->kind ? "com.delphix:embedded_data" : "com.delphix:hole_birth"; }
'''
                main = r'''int main(void) {
    nvlist_t label = {0};
    for (state = 0; state <= 3; ++state) {
        for (txg = 781; txg <= 811; ++txg) {
            int expected = RECOVERY ? state == 0 && txg == 810 : state == 1 && txg >= 782;
            if ((aether_label_validate(&label) == 0) != expected) return 1;
        }
    }
    state = RECOVERY ? 0 : 1; txg = 810; foreign = 1;
    return aether_label_validate(&label) == 0 ? 2 : 0;
}
'''
                target = folder / str(recovery)
                text = prefix + defines + '\n' + validator + main.replace('RECOVERY', str(int(recovery)))
                build = subprocess.run([cc, '-std=c17', '-Wall', '-Wextra', '-Werror', '-x', 'c', '-', '-o', str(target)], input=text, text=True, capture_output=True, timeout=30)
                self.assertEqual(build.returncode, 0, build.stderr)
                subprocess.run([str(target)], check=True, capture_output=True, timeout=5)

    def test_only_move_role_can_select_recovery(self):
        self.assertFalse(engine.recovery_selection('development-rescue-move', False))
        self.assertTrue(engine.recovery_selection('development-rescue-move', True))
        for role in ('development', 'installed', 'root-read', 'development-rescue-select', 'seed'):
            with self.assertRaises(ValueError):
                engine.recovery_selection(role, True)


if __name__ == '__main__':
    unittest.main()
