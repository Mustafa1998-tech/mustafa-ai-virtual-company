from __future__ import annotations

from copy import deepcopy
from typing import Any

# Built-in templates map steps onto the real seeded employees. Steps are
# resolved by id/role at run time; a missing employee fails the run honestly.
WORKFLOW_TEMPLATES: list[dict[str, Any]] = [
    {
        "key": "feature_delivery",
        "name": "تسليم ميزة جديدة",
        "description": "خطة، معمارية، تنفيذ، ثم تحقق مستقل من الجودة قبل التسليم.",
        "steps": [
            {
                "key": "plan",
                "title": "إعداد خطة التنفيذ وتقسيم العمل",
                "role": "ceo-assistant",
                "description": "حوّل الطلب إلى خطوات قابلة للتنفيذ مع معايير قبول واضحة.",
                "acceptance": "خطة مكتوبة تشمل الخطوات والمخاطر ومعايير القبول.",
                "depends_on": [],
            },
            {
                "key": "architecture",
                "title": "مراجعة المعمارية وتحديد الأثر التقني",
                "role": "cto",
                "description": "راجع الخطة وحدّد المكوّنات التقنية والواجهات والمخاطر.",
                "acceptance": "قرار معماري موثّق مع المكوّنات المتأثرة.",
                "depends_on": ["plan"],
            },
            {
                "key": "implementation",
                "title": "تنفيذ الميزة وكتابة الاختبارات",
                "role": "developer",
                "description": "نفّذ الميزة داخل مساحة العمل المعزولة مع اختبارات.",
                "acceptance": "ملفات مكتوبة واختبارات تعمل وأدلة تنفيذ مسجلة.",
                "depends_on": ["architecture"],
            },
            {
                "key": "verification",
                "title": "اختبار الميزة وتوثيق الأدلة",
                "role": "qa-engineer",
                "description": "تحقق مستقل من الميزة مقابل معايير القبول.",
                "acceptance": "تقرير تحقق مستقل مع نتائج الاختبارات.",
                "depends_on": ["implementation"],
            },
        ],
    },
    {
        "key": "bugfix",
        "name": "إصلاح عطل",
        "description": "تشخيص، إصلاح، ثم تحقق مستقل من زوال العطل.",
        "steps": [
            {
                "key": "triage",
                "title": "تشخيص العطل وتوثيق إعادة الإنتاج",
                "role": "qa-engineer",
                "description": "أعد إنتاج العطل وحدّد السبب الجذري المحتمل.",
                "acceptance": "خطوات إعادة إنتاج ونتيجة تشخيص مسجلة.",
                "depends_on": [],
            },
            {
                "key": "fix",
                "title": "تنفيذ إصلاح العطل",
                "role": "developer",
                "description": "أصلح السبب الجذري وأضف اختبار انحدار.",
                "acceptance": "إصلاح مكتوب واختبار انحدار ناجح.",
                "depends_on": ["triage"],
            },
            {
                "key": "verify_fix",
                "title": "التحقق من الإصلاح",
                "role": "qa-engineer",
                "description": "أعد تشغيل سيناريو العطل وتأكد من نجاح الإصلاح.",
                "acceptance": "نتيجة تحقق مستقلة تؤكد زوال العطل.",
                "depends_on": ["fix"],
            },
        ],
    },
    {
        "key": "release_review",
        "name": "مراجعة إصدار",
        "description": "تجهيز الإصدار، مراجعة تقنية وأمنية، ثم اعتماد جودة نهائي.",
        "steps": [
            {
                "key": "build",
                "title": "تجهيز الإصدار وتشغيل الاختبارات",
                "role": "developer",
                "description": "جهّز حزمة الإصدار وشغّل الاختبارات الموثقة.",
                "acceptance": "حزمة إصدار ونتائج اختبارات مسجلة.",
                "depends_on": [],
            },
            {
                "key": "technical_review",
                "title": "مراجعة تقنية وأمنية للإصدار",
                "role": "cto",
                "description": "راجع التغييرات والمخاطر الأمنية قبل الاعتماد.",
                "acceptance": "قرار مراجعة موثّق.",
                "depends_on": ["build"],
            },
            {
                "key": "qa_signoff",
                "title": "اعتماد الجودة النهائي",
                "role": "qa-engineer",
                "description": "تحقق نهائي مستقل قبل إعلان الإصدار.",
                "acceptance": "اعتماد جودة مستقل مسجل.",
                "depends_on": ["technical_review"],
            },
        ],
    },
    {
        "key": "presentation_prep",
        "name": "تحضير عرض تقديمي",
        "description": "مخطط، بناء العرض، ثم مراجعة جودة قبل العرض على المدير التنفيذي.",
        "steps": [
            {
                "key": "outline",
                "title": "إعداد مخطط العرض والرسائل الرئيسية",
                "role": "ceo-assistant",
                "description": "حدّد الجمهور والرسائل والأدلة المطلوبة.",
                "acceptance": "مخطط عرض مكتوب.",
                "depends_on": [],
            },
            {
                "key": "build_slides",
                "title": "بناء شرائح العرض",
                "role": "developer",
                "description": "أنشئ شرائح العرض بأدلة حقيقية من المهام.",
                "acceptance": "شرائح مكتملة مع مصادر.",
                "depends_on": ["outline"],
            },
            {
                "key": "review_slides",
                "title": "مراجعة العرض والتحقق من الدقة",
                "role": "qa-engineer",
                "description": "راجع الدقة والاتساق قبل العرض.",
                "acceptance": "ملاحظات مراجعة موثقة.",
                "depends_on": ["build_slides"],
            },
        ],
    },
]


def templates() -> list[dict[str, Any]]:
    return deepcopy(WORKFLOW_TEMPLATES)


def template_by_key(key: str) -> dict[str, Any] | None:
    for template in WORKFLOW_TEMPLATES:
        if template["key"] == key:
            return deepcopy(template)
    return None
