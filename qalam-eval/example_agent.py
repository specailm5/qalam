#!/usr/bin/env python3
"""
example_agent.py — وكيل مثال لتجربة وضع `run`.

يقرأ حالة JSON من المدخل القياسي، ويطبّق قواعد خط الأساس، ويخرج JSON.
ليس وكيلاً ذكياً، بل عيّنة تُثبت أن عقد التشغيل يعمل.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from baseline_rules import apply_rules  # noqa: E402


def main() -> int:
    payload = json.load(sys.stdin)
    text = payload.get("input", "")
    output, changes = apply_rules(text)
    print(
        json.dumps(
            {
                "text": output,
                "changes": [
                    {
                        "before": change["rule"],
                        "after": change["reason"],
                    }
                    for change in changes
                ],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
