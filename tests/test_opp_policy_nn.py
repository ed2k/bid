import os
import sys
import tempfile
import unittest

import torch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(REPO_ROOT, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "src"))

from bid import tensor_arena as ga  # noqa: E402
from bid.opp_policy_nn import (  # noqa: E402
    _POST_CHECKPOINT_FEATURES,
    OpponentPolicyNet,
)


class TestOpponentPolicyCheckpointCompat(unittest.TestCase):

    def test_legacy_checkpoint_remaps_features_by_name(self):
        # A checkpoint trained before the 6 newer features existed.
        legacy_keys = [k for k in ga.FEATURE_KEYS
                       if k not in _POST_CHECKPOINT_FEATURES]
        self.assertEqual(len(legacy_keys), ga.NUM_FEATURES - len(_POST_CHECKPOINT_FEATURES))

        torch.manual_seed(0)
        legacy = OpponentPolicyNet(num_features=len(legacy_keys), hidden_dim=16)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "legacy.pt")
            torch.save({
                "state_dict": legacy.state_dict(),
                "num_features": len(legacy_keys),
                "hist_len": legacy.hist_len,
                "num_styles": legacy.num_styles,
                "hidden_dim": 16,
            }, path)
            loaded = OpponentPolicyNet.from_checkpoint(path, device="cpu")

        self.assertEqual(loaded.num_features, len(legacy_keys))
        self.assertEqual(tuple(loaded.input_feature_keys), tuple(legacy_keys))

        X = torch.randn(4, ga.NUM_FEATURES)
        calls = torch.full((4, loaded.hist_len), 38, dtype=torch.long)
        mask = torch.zeros(4, 38, dtype=torch.bool)
        mask[:, :3] = True

        with torch.no_grad():
            got = loaded.forward_logits(X, calls, style_id=0)
            # Feeding the checkpoint's own 158-column layout directly must
            # produce exactly the same logits.
            idx = torch.tensor([ga.FEAT_TO_COL[k] for k in legacy_keys])
            want = legacy.forward_logits(X.index_select(-1, idx), calls, style_id=0)

        self.assertTrue(torch.allclose(got, want, atol=1e-5))


if __name__ == "__main__":
    unittest.main()
