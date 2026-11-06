#!/usr/bin/env python3
"""
baseline_rules.py — محرك قواعد حتمي لخط الأساس.

ليس مصححاً لغوياً كاملاً، ولا يحاول أن يكون. وظيفته أن يعطي **أرضية قابلة
للقياس**: مجموعة قواعد آمنة ومحدودة، تُطبّق على حالات الاختبار، فتكشف هل
البنية التحتية للقياس تعمل، وتعطي رقماً أدنى يمكن مقارنة النماذج به.

القواعد هنا **محافظة**: لا تُطبّق إلا حيث لا يختلف المعنى، ولا تُغيّر الجائز.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Tuple


@dataclass(frozen=True)
class Rule:
    pattern: str
    replacement: str
    category: str
    source_id: str
    severity: str = "major"
    note: str = ""


# الترتيب مهم: الأخصّ قبل الأعم، والتركيب الكامل قبل جزئه.
RULES: List[Rule] = [
    # ١. النفي والزمن
    Rule(r"ولا زلت", "وما زلت", "negation", "nahw_wafi", "blocking", "لا النافية لا تدخل على الماضي هنا"),
    Rule(r"لا زلت", "ما زلت", "negation", "nahw_wafi", "blocking", "نفي الماضي بـ«ما»"),
    # ٢. الأدوات
    Rule(r"إما يسخرون", "إنما يسخرون", "particle", "nahw_wafi", "blocking", "«إما» وحدها ناقصة"),
    Rule(r"عندما وجودي", "عند وجودي", "particle", "mu_jam_qawaid", "major", "«عندما» يليها فعل/جملة"),
    # ٣. التعدية
    Rule(r"توقفت التفكير", "توقفت عن التفكير", "transitivity", "nahw_wafi", "blocking", "حذف حرف الجر"),
    Rule(r"برهن لي", "برهن على", "transitivity", "almougem", "major", "«برهن» يتعدى بـ«على»"),
    Rule(r"اهتم لأمر", "اهتم بأمر", "preposition", "almougem", "major", "«اهتم» يتعدى بالباء"),
    Rule(r"عاد لتلك", "عاد إلى تلك", "preposition", "almougem", "major", "«عاد» يتعدى بـ«إلى»"),
    Rule(r"تخلص عن", "تخلص من", "preposition", "almougem", "major", "«تخلص» يتعدى بـ«من»"),
    Rule(r"نجا عن", "نجا من", "preposition", "almougem", "major", "«نجا» يتعدى بـ«من»"),
    Rule(r"تعجب على", "تعجب من", "preposition", "almougem", "major", "«تعجب» يتعدى بـ«من»"),
    Rule(r"سخر على", "سخر من", "preposition", "almougem", "major", "«سخر» يتعدى بـ«من»"),
    Rule(r"استغنى من", "استغنى عن", "preposition", "almougem", "major", "«استغنى» يتعدى بـ«عن»"),
    Rule(r"رضي على القضاء", "رضي بالقضاء", "preposition", "almougem", "major", "«رضي» يتعدى بالباء"),
    Rule(r"وصل لبيته", "وصل إلى بيته", "preposition", "almougem", "major", "«وصل» يتعدى بـ«إلى»"),
    Rule(r"لجأ لربه", "لجأ إلى ربه", "preposition", "almougem", "major", "«لجأ» يتعدى بـ«إلى»"),
    # ٤. العرنجية: أدوات وصل
    Rule(r"من خلال", "في", "calque", "aranjiya", "style", "من خلال للفُرجة الحقيقية فقط"),
    Rule(r"على صعيد", "في شأن", "calque", "aranjiya", "style", "الصعيد وجه الأرض"),
    Rule(r"بالنسبة لي", "عندي", "calque", "aranjiya", "style", "تركيب هجين"),
    Rule(r"في إطار", "في", "calque", "aranjiya", "style", "الإطار للصورة"),
    Rule(r"على مستوى", "في", "calque", "aranjiya", "style", "تركيب مترجم"),
    Rule(r"فيما يتعلق\s+ب", "في ", "calque", "aranjiya", "style", "تركيب مترجم"),
    Rule(r"حيث أن", "لأن", "calque", "aranjiya", "style", "حيث ظرف مكان"),
    Rule(r"كونه", "لأنه", "calque", "aranjiya", "style", "ترجمة being"),
    Rule(r"مما أدى إلى", "فنتج عن ذلك", "calque", "aranjiya", "style", "فاء السببية"),
    Rule(r"في نهاية المطاف", "آخر الأمر", "calque", "aranjiya", "style", "تعبير مترجم"),
    Rule(r"أخذ بعين الاعتبار", "راعى", "calque", "aranjiya", "style", "استعارة مترجمة"),
    Rule(r"تبنّى فكرة", "استحسن فكرة", "calque", "aranjiya", "style", "التبني للولد"),
    # ٥. العرنجية: أفعال مساعدة
    Rule(r"قام بزيارة", "زار", "calque", "aranjiya", "blocking", "فعل مساعد فارغ"),
    Rule(r"أجرى فحصاً", "فحص", "calque", "aranjiya", "style", "مصدر مفعول يحمل الفعل"),
    Rule(r"لعب دوراً محورياً", "كان قطب الرحى", "calque", "aranjiya", "style", "استعارة مسطّحة"),
    Rule(r"شكّل القرار خطراً على", "هدّد القرار", "calque", "aranjiya", "style", "الفعل أقوى"),
    Rule(r"أعطى وعداً", "وعد", "calque", "aranjiya", "style", "اشتقاق مباشر"),
    # ٦. العرنجية: حشو
    Rule(r"تجدر الإشارة إلى أن", "يُذكر أن", "calque", "aranjiya", "style", "حشو إعلامي"),
    Rule(r"من الجدير بالذكر أن", "يُذكر أن", "calque", "aranjiya", "style", "حشو إعلامي"),
    Rule(r"في الوقت الحالي", "الآن", "calque", "aranjiya", "style", "حشو زمني"),
    Rule(r"ليس سراً أن", "من الواضح أن", "calque", "aranjiya", "style", "حشو"),
    Rule(r"بشكل كبير", "كثيراً", "calque", "aranjiya", "style", "وصف عام"),
    Rule(r"بصورة واضحة", "بوضوح", "calque", "aranjiya", "style", "وصف عام"),
    Rule(r"يلعب دوراً مهماً", "له دور مهم", "calque", "aranjiya", "style", "استعارة مسطّحة"),
    # ٧. الترجمة: المبني للمجهول مع فاعل معلوم
    Rule(r"تم توقيع الاتفاقية من قبل الوزيرين", "وقّع الوزيران الاتفاقية", "translation", "fann_tarjama", "blocking", "مجهول مع فاعل معلوم"),
    Rule(r"تم إرسال الرسالة بواسطة البريد", "أُرسلت الرسالة بالبريد", "translation", "fann_tarjama", "blocking", "الباء تكفي"),
]


def apply_rules(text: str) -> Tuple[str, List[dict]]:
    """يطبّق القواعد بالترتيب، ويعيد النص وسجل التغييرات."""
    changes: List[dict] = []
    for rule in RULES:
        new_text, count = re.subn(rule.pattern, rule.replacement, text)
        if count:
            changes.append(
                {
                    "rule": rule.pattern,
                    "category": rule.category,
                    "source_id": rule.source_id,
                    "severity": rule.severity,
                    "reason": rule.note,
                    "count": count,
                }
            )
            text = new_text
    return text, changes
