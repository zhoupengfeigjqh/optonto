"""模型选择与凭据分离，不读取真实模型配置或调用远端。"""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import llm_utils  # noqa: E402
from errors import NotConfiguredError  # noqa: E402


class ModelConfigTest(unittest.TestCase):
    def setUp(self):
        self.client = self.enterContext(patch.object(llm_utils, "ChatOpenAI"))
        self.yaml = self.enterContext(patch.object(Path, "read_text"))
        self.enterContext(patch.dict(os.environ, {
            "LLM_MODEL": "old-model", "LLM_API_KEY": "wrong-key",
            "DEEPSEEK_API_KEY": "first-key", "OTHER_KEY": "second-key",
        }, clear=True))

    def test_first_entry_wins_and_next_call_reads_changes(self):
        first = "- {model: deepseek-flash, api_key: $DEEPSEEK_API_KEY}"
        second = "- {model: other, api_key: $OTHER_KEY, base_url: 'https://example.test/v1'}"
        self.yaml.return_value = f"models:\n{first}\n{second}"
        llm_utils.build_llm()
        args = self.client.call_args.kwargs
        self.assertEqual(args["model"], "deepseek-flash")
        self.assertEqual(args["openai_api_key"], "first-key")
        self.assertEqual(args["openai_api_base"], "https://api.deepseek.com")
        self.yaml.return_value = f"models:\n{second}\n{first}"
        llm_utils.build_llm(streaming=False)
        args = self.client.call_args.kwargs
        self.assertEqual(args["model"], "other")
        self.assertEqual(args["openai_api_key"], "second-key")
        self.assertEqual(args["openai_api_base"], "https://example.test/v1")

    def test_invalid_config_never_falls_back_or_discloses_secrets(self):
        for config in (
            "models: []",
            "models: [{model: '', api_key: $DEEPSEEK_API_KEY}]",
            "models: [{model: other, api_key: $OTHER_KEY}]",
            "models: [{model: other, api_key: $MISSING, base_url: 'https://example.test'}]",
            "models: [{model: other, api_key: secret-literal}]",
            "models: [secret-literal",
        ):
            with self.subTest(config=config):
                self.yaml.return_value = config
                with self.assertRaises(NotConfiguredError) as ctx:
                    llm_utils.build_llm()
                self.assertNotIn("secret-literal", str(ctx.exception))
        self.client.assert_not_called()
