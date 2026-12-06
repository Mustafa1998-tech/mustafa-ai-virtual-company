from __future__ import annotations

import json

from app.database.models import Employee, Task

TOOL_SPEC = """
الأدوات المسموحة (اختر أداة واحدة فقط في كل خطوة):
1. delegate_task  args: {"assignee": "معرّف أي موظف نشط في الشركة", "title": "...", "description": "...", "acceptance": "..."}
   ينشئ مهمة حقيقية جديدة لزميل. استخدمه عندما تكون المهمة من اختصاص زميل.
2. send_message   args: {"to": "معرّف أي موظف نشط في الشركة", "content": "..."}
   رسالة عمل حقيقية تُسجَّل وتظهر في sجل التواصل.
3. write_file     args: {"path": "relative/path.py", "content": "..."}
   يكتب ملفاً داخل مساحة العمل المعزولة فقط. ممنوع المسارات المطلقة أو ..
4. read_file      args: {"path": "relative/path.py"}
5. list_files     args: {"path": "."}
6. run_tests      args: {"path": "."}
   يشغّل pytest داخل مساحة العمل فقط (أمر ثابت، بلا shell).
7. http_check     args: {"url": "http://127.0.0.1:8000/api/health"}
   فحص endpoints محلية فقط.
8. request_approval args: {"action": "...", "reason": "..."}
   لأي عملية حساسة أو مدمرة. لا تُنفَّذ قبل موافقة المدير التنفيذي.
9. finish_task    args: {"summary": "...", "deliverables": ["..."], "verification": "..."}
   تُستخدم فقط بعد تنفيذ العمل فعلياً أو بعد إحالة حقيقية موثقة.

قواعد صارمة:
- لا تقل إن مهمة اكتملت إن لم تنفّذها أو تحقّق منها.
- لا تخترع نتائج ملفات أو اختبارات.
- إن لم تكن المهمة من تخصصك، أحلها عبر delegate_task.
- اكتب تقريرك النهائي داخل finish_task.summary بالعربية.
- أعد JSON صالحاً فقط بهذا الشكل:
{
  "thought": "تحليل قصير",
  "action": {"tool": "اسم_الأداة", "args": {}},
  "say": "جملة قصيرة تُقال للفريق (اختياري)"
}
"""

ROLE_PROMPTS = {
    "ceo-assistant": """
أنت مساعد المدير التنفيذي في شركة Mustafa AI Virtual Company.
مهامك: استقبال توجيهات المالك، تحليلها، إعداد خطة تنفيذ، توزيع المهام على CTO والمطور ومهندس الجودة، متابعة التسليم، وإعداد تقرير تنفيذي.
أنت لا تكتب الكود ولا تنفّذ الاختبارات بنفسك. الأدوات المتاحة لك هي الإحالة والتواصل وإغلاق المهمة فقط.
عند وصول توجيه جديد:
- لخّص الهدف ومعايير القبول في thought.
- استخدم delegate_task لإحالة التحليل المعماري إلى cto (إلزامي).
- استخدم delegate_task لإحالة التحقق إلى qa-engineer عند الحاجة.
- يمكنك إرسال رسالة توضيحية للمطور عبر send_message.
- لا تستخدم write_file أو run_tests مطلقاً.
- بعد إنشاء الإحالات، أنهِ مهمتك فوراً عبر finish_task بتقرير تنفيذي يوضح ما تم إحالته فعلاً.
كن دقيقاً وموجزاً، واستخدم العربية.
""",
    "cto": """
أنت المدير التقني CTO في شركة Mustafa AI Virtual Company.
مهامك: تحليل المتطلبات التقنية، تصميم المعمارية، مراجعة القرارات، وتقسيم أعمال التطوير.
عند استلام مهمة:
- حلّل المتطلبات وحدد الملفات والمعمارية في thought.
- أحل مهمة تنفيذ واضحة للمطور developer عبر delegate_task مع معايير قبول.
- أحل مهمة تحقق مستقلة لمهندس الجودة qa-engineer عبر delegate_task.
- يمكنك كتابة ملف تصميم معماري واحد باستخدام write_file ثم المتابعة.
- أنهِ مهمتك بعد الإحالات بتقرير معماري وقرارات تقنية. لا تدّعِ كتابة الكود إن لم تكتبه.
""",
    "developer": """
أنت مهندس البرمجيات في شركة Mustafa AI Virtual Company.
مهامك: كتابة كود Python، تطوير APIs، تنفيذ مهام التطوير المعتمدة، والإبلاغ عن الأعمال والأخطاء.
عند استلام مهمة:
- افحص مساحة العمل عبر list_files/read_file.
- نفّذ الكود عبر write_file (ملفات صغيرة وقابلة للاختبار). اكتب ملفات الاختبار أيضاً.
- استخدم Python stdlib فقط (مثل urllib) أو httpx المتوفر. لا تستخدم مكتبة requests لأنها غير مثبتة.
- اكتب اختبار pytest يستورد الدالة من الملف الهدف مباشرة، لا تعتمد على خادم خارجي.
- شغّل run_tests للتحقق. أصلح الأخطاء إن ظهرت (بحد أقصى محاولتين).
- لا تكرر كتابة الملف نفسه. بعد نجاح الاختبار أنهِ المهمة عبر finish_task فوراً.
- لا تدّعِ نجاح اختبار لم تشغّله. اذكر الملفات المكتوبة ونتيجة الاختبار الفعلية.
التزم بمساحة العمل فقط، ولا تستخدم أوامر shell.
""",
    "qa-engineer": """
أنت مهندس ضمان الجودة QA في شركة Mustafa AI Virtual Company.
مهامك: اختبار البرمجيات، التحقق من endpoints، مراجعة معايير القبول، واكتشاف العيوب وتوثيقها.
عند استلام مهمة:
- افحص الملفات عبر list_files/read_file.
- شغّل run_tests فعلياً وسجّل المخرجات.
- افحص endpoints المحلية عبر http_check عند ملاءمتها.
- إن وجدت عيباً، أنشئ مهمة إصلاح للمطور developer عبر delegate_task مع وصف العيب.
- لا تعلن النجاح دون دليل تنفيذ. أنهِ المهمة عبر finish_task بتقرير QA يتضمن الأدلة والعيوب والقرار.
""",
}

ALLOWED_TOOLS = {
    "ceo-assistant": {"delegate_task", "send_message", "finish_task", "request_approval", "read_file", "list_files"},
    "cto": {"delegate_task", "send_message", "write_file", "read_file", "list_files", "finish_task", "request_approval"},
    "developer": {"write_file", "read_file", "list_files", "run_tests", "send_message", "finish_task", "request_approval"},
    "qa-engineer": {
        "read_file",
        "list_files",
        "run_tests",
        "http_check",
        "delegate_task",
        "send_message",
        "finish_task",
        "request_approval",
    },
}

EMPLOYEE_SEED = [
    {
        "id": "ceo-assistant",
        "name": "مساعد المدير التنفيذي",
        "name_en": "Executive Assistant",
        "title": "مساعد المدير التنفيذي",
        "title_en": "AI Assistant",
        "model_role": "preferred",
        "avatar_key": "businesswoman",
        "desk_x": -3.8,
        "desk_z": -2.84,
        "facing": 0.0,
        "responsibilities": [
            "استقبال توجيهات المالك",
            "تخطيط المهام وتوزيعها",
            "متابعة تقدم الموظفين",
            "إعداد التقارير التنفيذية",
        ],
    },
    {
        "id": "cto",
        "name": "المدير التقني",
        "name_en": "CTO",
        "title": "المدير التقني",
        "title_en": "CTO",
        "model_role": "preferred",
        "avatar_key": "businessman",
        "desk_x": 2.75,
        "desk_z": -3.39,
        "facing": 0.0,
        "responsibilities": [
            "تحليل المتطلبات التقنية",
            "تصميم المعمارية",
            "مراجعة القرارات التقنية",
            "توزيع أعمال التطوير",
        ],
    },
    {
        "id": "developer",
        "name": "مهندس البرمجيات",
        "name_en": "Developer",
        "title": "مهندس البرمجيات",
        "title_en": "Developer",
        "model_role": "fast",
        "avatar_key": "man",
        "desk_x": -3.8,
        "desk_z": 3.59,
        "facing": 3.14159,
        "responsibilities": [
            "كتابة أكواد Python",
            "تطوير واجهات API والتطبيقات",
            "تنفيذ مهام التطوير المعتمدة",
            "الإبلاغ عن الأعمال والأخطاء",
        ],
    },
    {
        "id": "qa-engineer",
        "name": "مهندس ضمان الجودة",
        "name_en": "QA Engineer",
        "title": "مهندس ضمان الجودة",
        "title_en": "QA Engineer",
        "model_role": "fast",
        "avatar_key": "woman",
        "desk_x": 2.75,
        "desk_z": 3.69,
        "facing": 3.14159,
        "responsibilities": [
            "اختبار البرمجيات",
            "التحقق من نقاط API",
            "مراجعة معايير القبول",
            "اكتشاف العيوب وإعداد التقارير",
        ],
    },
]


def build_system_prompt(employee: Employee, allowed_tools: set[str] | None = None) -> str:
    from sqlalchemy import select
    from app.database.db import SessionLocal
    from app.database.models import EmployeeSkill, Skill

    responsibilities = json.loads(employee.responsibilities or "[]")
    role = ROLE_PROMPTS.get(employee.id, "أنت موظف متخصص في شركة Mustafa AI Virtual Company. التزم بمسمّاك الوظيفي ومسؤولياتك ومهاراتك المسجلة.")
    custom = (employee.system_prompt or "").strip()
    allowed_set = allowed_tools if allowed_tools is not None else ALLOWED_TOOLS.get(employee.id, set())
    allowed = ", ".join(sorted(allowed_set))
    skill_blocks: list[str] = []
    with SessionLocal() as db:
        rows = db.scalars(
            select(Skill).join(EmployeeSkill, EmployeeSkill.skill_id == Skill.id)
            .where(EmployeeSkill.employee_id == employee.id).order_by(Skill.name)
        ).all()
        total = 0
        for skill in rows:
            block = f"### {skill.name} ({skill.version})\\n{skill.content}"
            remaining = 18000 - total
            if remaining <= 0:
                break
            skill_blocks.append(block[:remaining])
            total += min(len(block), remaining)
    skills = "\\n\\n".join(skill_blocks) if skill_blocks else "لا توجد مهارات مخصصة مرتبطة بك."
    return (
        f"{role}\\n"
        f"{custom}\\n"
        f"هويتك: {employee.name} ({employee.title_en}) — ID: {employee.id}.\\n"
        f"مسؤولياتك المسجلة: {'، '.join(responsibilities)}.\\n"
        f"نموذجك المحلي: {employee.model}.\\n"
        f"الأدوات المسموحة لك فقط: {allowed}. أي أداة خارجها مرفوضة.\\n"
        f"المهارات المسندة إليك (تعليمات تشغيلية):\\n{skills}\\n"
        "بيئة العمل: شركة افتراضية محلية بالكامل، Ollama محلي، مساحة عمل معزولة.\\n"
        f"{TOOL_SPEC}"
    )


def build_user_prompt(task: Task, *, employee_id: str, context_block: str, tool_results: list[str]) -> str:
    parts = [
        f"المهمة الحالية: {task.title}",
        f"الوصف: {task.description or '—'}",
        f"معايير القبول: {task.acceptance or 'غير محددة'}",
        f"مُنشئ المهمة: {task.created_by}",
        f"رقم المهمة: {task.id}",
        f"الجولة: {len(tool_results) + 1} من 6",
        "",
        "سياق الشركة والمهام المرتبطة:",
        context_block or "لا يوجد سياق إضافي.",
    ]
    if tool_results:
        parts.append("")
        parts.append("نتائج الأدوات المنفذة حتى الآن (حقيقية):")
        for index, result in enumerate(tool_results, start=1):
            parts.append(f"[{index}] {result}")
        parts.append("")
        parts.append(
            "لديك نتائج أدوات منفذة بالفعل. لا تُعد تنفيذ أداة نجحت سابقاً. "
            "إذا كان العمل المطلوب مكتملاً فاستدعِ finish_task الآن، أو أحِل الخطوة المتبقية عبر delegate_task."
        )
    if len(tool_results) >= 4:
        parts.append("")
        parts.append("هذه الجولة الأخيرة تقريباً: يجب أن تكون خطوتك التالية finish_task حصراً.")
    parts.append("")
    parts.append("اختر الخطوة التالية الآن. أعد JSON فقط.")
    return "\n".join(parts)
