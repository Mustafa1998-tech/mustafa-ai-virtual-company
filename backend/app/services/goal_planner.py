"""Goal planning: turn a natural-language goal into agents + tasks.

Roles are NOT a closed list. The planner infers the professions a goal needs
(sales, radiologist, lawyer, teacher, engineer, analyst, or anything named in
the prompt) and describes each agent fully. Two planners exist:

* ``HeuristicPlanner`` — deterministic, offline, always available. It detects
  domains and explicit profession mentions in Arabic/English.
* LLM planning (optional, ``GOAL_PLANNER=llm``) — asks the local Ollama model
  for a JSON plan, validates/sanitizes it, and falls back to the heuristic
  planner on any failure. Tests inject a fake planner instead.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any

SAFE_TOOLS = ["read_file", "list_files", "write_file", "send_message", "request_approval", "finish_task"]
WORK_TOOLS = SAFE_TOOLS + ["delegate_task"]
TECH_TOOLS = WORK_TOOLS + ["run_tests", "http_check"]

REGULATED_DISCLAIMER = (
    "وكيل مساعد للبحث والفرز والتوثيق والتحضير فقط، وليس بديلاً عن مختص مرخص. "
    "أي قرار مهني نهائي (تشخيص/علاج/وصفة أو التزام قانوني) يتطلب مراجعة وموافقة "
    "بشرية مؤهلة قبل الاعتماد أو الإرسال، مع حماية البيانات الحساسة وتدقيق كل خطوة."
)


@dataclass
class AgentSpec:
    role_key: str
    name: str
    name_en: str
    title: str
    title_en: str
    department: str
    description: str
    skills: list[str] = field(default_factory=list)
    tools: list[str] = field(default_factory=lambda: list(WORK_TOOLS))
    avatar_key: str = "businessman"
    regulated: bool = False
    success_metrics: list[str] = field(default_factory=list)
    reason: str = ""


@dataclass
class TaskSpec:
    key: str
    title: str
    description: str
    agent_role: str
    depends_on: tuple[str, ...] = ()
    acceptance: str = ""


@dataclass
class GoalPlan:
    title: str
    summary: str
    agents: list[AgentSpec]
    tasks: list[TaskSpec]
    regulated: bool = False
    planner: str = "heuristic"

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "summary": self.summary,
            "regulated": self.regulated,
            "planner": self.planner,
            "agents": [vars(a) for a in self.agents],
            "tasks": [{**vars(t), "depends_on": list(t.depends_on)} for t in self.tasks],
        }


def _agent(role_key, name, title, title_en, dept, desc, skills, avatar="businessman",
           tools=None, regulated=False, metrics=None, reason=""):
    return AgentSpec(
        role_key=role_key, name=name, name_en=title_en, title=title, title_en=title_en,
        department=dept, description=desc, skills=skills,
        tools=list(tools or WORK_TOOLS), avatar_key=avatar, regulated=regulated,
        success_metrics=metrics or ["إنجاز المهمة المسندة بجودة قابلة للمراجعة"],
        reason=reason or f"الهدف يحتاج دور {title}",
    )


# Domain recipes are *examples of inference*, not a closed role list: explicit
# profession mentions and unknown goals still generate their own agents below.
def _sales_plan(prompt: str) -> GoalPlan:
    agents = [
        _agent("sales-agent", "وكيل مبيعات", "وكيل مبيعات", "Sales Agent", "المبيعات",
               "يبني عروضاً ورسائل بيع ويتابع الفرص ويحوّل الاهتمام إلى اجتماعات وصفات مؤهلة.",
               ["اكتشاف احتياج العميل", "كتابة عروض بيع", "إدارة خط الفرص", "التفاوض"],
               metrics=["عدد الفرص المؤهلة", "نسبة تحويل العروض إلى اجتماعات"]),
        _agent("market-researcher", "باحث سوق", "باحث سوق", "Market Researcher", "المبيعات",
               "يدرس السوق والمنافسين والعملاء المستهدفين ويقدّم أدلة قابلة للتحقق.",
               ["تحليل السوق", "دراسة المنافسين", "تحديد شرائح العملاء"], avatar="businesswoman"),
        _agent("copywriter", "كاتب محتوى تسويقي", "كاتب محتوى تسويقي", "Copywriter", "التسويق",
               "يكتب رسائل وعروضاً تسويقية واضحة بالعربية والإنجليزية.",
               ["كتابة إعلانية", "رسائل بريد بيعية", "صفحات هبوط"], avatar="woman"),
    ]
    tasks = [
        TaskSpec("research", "بحث السوق والعملاء المستهدفين", prompt, "market-researcher",
                 acceptance="تقرير سوق بأدلة وشرائح عملاء واضحة"),
        TaskSpec("offer", "بناء العرض البيعي وخطة التواصل", prompt, "sales-agent", ("research",),
                 acceptance="عرض بيعي وخطة تواصل قابلة للتنفيذ والقياس"),
        TaskSpec("copy", "كتابة رسائل البيع والعرض التقديمي", prompt, "copywriter", ("offer",),
                 acceptance="رسائل جاهزة للمراجعة البشرية قبل الإرسال"),
    ]
    return GoalPlan("هدف مبيعات", "فريق مبيعات مولّد تلقائياً من الهدف", agents, tasks)


def _radiology_plan(prompt: str) -> GoalPlan:
    agents = [
        _agent("radiologist", "دكتور أشعة", "طبيب أشعة مساعد", "Radiologist Agent", "الأشعة",
               "ينظم دراسات الأشعة، يقارن الفحوصات السابقة، يفرز الحالات العاجلة للمراجعة، "
               "ويحضّر مسودة تقرير منظمة. " + REGULATED_DISCLAIMER,
               ["تنظيم دراسات الأشعة", "مقارنة الفحوصات السابقة", "فرز الحالات العاجلة",
                "صياغة مسودة تقرير أشعة", "حماية بيانات المرضى"],
               tools=SAFE_TOOLS, regulated=True,
               metrics=["زمن تحضير المسودة", "اكتمال عناصر التقرير", "دقة فرز العاجل للمراجعة"],
               reason="الهدف طبي تخصصي: أشعة تشخيصية"),
        _agent("imaging-coordinator", "منسق تصوير طبي", "منسق تصوير طبي", "Imaging Coordinator",
               "الأشعة", "ينسق جدولة الدراسات واكتمال الملفات والمتابعة دون أي قرار تشخيصي.",
               ["جدولة الفحوصات", "اكتمال الملفات", "متابعة الحالات"], avatar="businesswoman",
               tools=SAFE_TOOLS, regulated=True),
    ]
    tasks = [
        TaskSpec("organize", "تنظيم دراسات الأشعة وفرز الحالات العاجلة للمراجعة", prompt,
                 "imaging-coordinator",
                 acceptance="قائمة دراسات منظمة وحالات عاجلة موسومة لمراجعة طبيب مرخص"),
        TaskSpec("draft", "تحضير مسودة تقرير أشعة ومقارنة الفحوصات السابقة", prompt,
                 "radiologist", ("organize",),
                 acceptance="مسودة تقرير منظمة بانتظار مراجعة وتوقيع طبيب أشعة مرخص؛ لا تشخيص نهائي من الوكيل"),
    ]
    return GoalPlan("هدف أشعة تشخيصية", "فريق أشعة مساعد بصلاحيات مقيدة وبوابة موافقة",
                    agents, tasks, regulated=True)


def _regulated_plan(prompt: str, kind: str) -> GoalPlan:
    if kind == "medical":
        spec = _agent("doctor", "وكيل دكتور", "طبيب مساعد", "Doctor Agent", "الصحة",
                      "يفرز المعلومات الصحية ويحضّر ملخصات وأسئلة للطبيب. " + REGULATED_DISCLAIMER,
                      ["فرز المعلومات الصحية", "تلخيص الحالات", "تحضير أسئلة للطبيب"],
                      tools=SAFE_TOOLS, regulated=True)
        title = "هدف صحي"
    else:
        spec = _agent("lawyer", "وكيل محامي", "مساعد قانوني", "Lawyer Agent", "القانون",
                      "يبحث ويحضّر مسودات وملخصات قانونية للمراجعة. " + REGULATED_DISCLAIMER,
                      ["بحث قانوني", "صياغة مسودات", "تلخيص العقود"],
                      tools=SAFE_TOOLS, regulated=True, avatar="businesswoman")
        title = "هدف قانوني"
    tasks = [TaskSpec("prepare", f"تحضير وفرز: {prompt[:80]}", prompt, spec.role_key,
                      acceptance="مسودة منظمة بانتظار مراجعة وموافقة مختص مرخص")]
    return GoalPlan(title, "وكيل مهني منظم بصلاحيات مقيدة", [spec], tasks, regulated=True)


_DOMAIN_RULES: list[tuple[tuple[str, ...], Any]] = [
    (("أشعة", "اشعه", "radiolog", "x-ray", "ct scan", "mri", "تصوير طبي"), _radiology_plan),
    (("مبيعات", "بيع", "sales", "عملاء جدد", "تسويق منتج"), _sales_plan),
    (("دكتور", "طبيب", "doctor", "مريض", "عيادة", "صحي"), lambda p: _regulated_plan(p, "medical")),
    (("محامي", "قانون", "lawyer", "عقد", "قضية"), lambda p: _regulated_plan(p, "legal")),
]

# Explicit profession mentions -> open-ended role generation (not a closed list:
# any "وكيل <مهنة>" / "<profession> agent" phrase also generates a role).
_PROFESSIONS = {
    "معلم": ("teacher", "وكيل معلم", "معلم", "Teacher Agent", "التعليم"),
    "teacher": ("teacher", "وكيل معلم", "معلم", "Teacher Agent", "التعليم"),
    "مهندس": ("engineer", "وكيل مهندس", "مهندس", "Engineer Agent", "الهندسة"),
    "engineer": ("engineer", "وكيل مهندس", "مهندس", "Engineer Agent", "الهندسة"),
    "محلل": ("analyst", "وكيل محلل", "محلل", "Analyst Agent", "التحليل"),
    "analyst": ("analyst", "وكيل محلل", "محلل", "Analyst Agent", "التحليل"),
    "مصمم": ("designer", "وكيل مصمم", "مصمم", "Designer Agent", "التصميم"),
    "محاسب": ("accountant", "وكيل محاسب", "محاسب", "Accountant Agent", "المالية"),
    "موارد بشرية": ("hr-specialist", "أخصائي موارد بشرية", "أخصائي موارد بشرية", "HR Specialist Agent", "الموارد البشرية"),
    "دعم فني": ("support-agent", "وكيل دعم فني", "أخصائي دعم فني", "Support Agent", "الدعم"),
}


class HeuristicPlanner:
    """Deterministic offline planner; the safety net when no LLM is available."""

    def plan(self, prompt: str) -> GoalPlan:
        text = prompt.strip()
        lowered = text.lower()
        for keywords, builder in _DOMAIN_RULES:
            if any(k in lowered for k in keywords):
                return builder(text)
        for keyword, (role_key, name, title, title_en, dept) in _PROFESSIONS.items():
            if keyword in lowered:
                spec = _agent(role_key, name, title, title_en, dept,
                              f"وكيل متخصص في {title} يعمل على الهدف المطلوب بمهارات مهنية واضحة.",
                              [f"خبرة {title}", "تحليل المتطلبات", "توثيق النتائج"],
                              tools=TECH_TOOLS if role_key == "engineer" else WORK_TOOLS)
                return GoalPlan(f"هدف {title}", f"وكيل {title} مولّد من البرومبت", [spec],
                                [TaskSpec("execute", text[:100], text, role_key,
                                          acceptance="نتيجة موثقة قابلة للمراجعة")])
        # Open-ended fallback: "وكيل <مهنة>" / "<x> agent" names the profession.
        match = re.search(r"(?:وكيل|agent)\s+([^\s،,.:؛]{2,30}(?:\s+[^\s،,.:؛]{2,30})?)", lowered)
        profession = match.group(1).strip() if match else "منسق تنفيذ"
        slug = re.sub(r"[^a-z0-9]+", "-", profession).strip("-") or "goal-specialist"
        coordinator = _agent("goal-coordinator", "منسق الهدف", "منسق تنفيذ", "Goal Coordinator",
                             "العمليات", "يفكك الهدف ويوزع المهام ويتابع الاعتماديات والنتائج.",
                             ["تخطيط", "توزيع مهام", "متابعة مؤشرات"], avatar="businesswoman")
        specialist = _agent(f"specialist-{slug}"[:40], f"وكيل {profession}", profession.title(),
                            f"{profession.title()} Agent", "تخصصي",
                            f"وكيل متخصص مولّد من البرومبت لمهنة: {profession}.",
                            [profession, "تنفيذ متخصص", "توثيق"])
        tasks = [
            TaskSpec("plan", "تفكيك الهدف وخطة التنفيذ", text, "goal-coordinator",
                     acceptance="خطة مهام واعتماديات واضحة"),
            TaskSpec("execute", f"تنفيذ تخصصي: {text[:80]}", text, specialist.role_key, ("plan",),
                     acceptance="نتيجة موثقة قابلة للمراجعة"),
        ]
        return GoalPlan(text[:80] or "هدف جديد", "فريق مولّد تلقائياً من الهدف",
                        [coordinator, specialist], tasks)


def _sanitize_llm_plan(raw: dict[str, Any], prompt: str) -> GoalPlan:
    agents: list[AgentSpec] = []
    for item in (raw.get("agents") or [])[:8]:
        title_en = str(item.get("title_en") or item.get("title") or "Specialist Agent")[:80]
        role_key = re.sub(r"[^a-z0-9]+", "-", title_en.lower()).strip("-") or "specialist"
        regulated = bool(item.get("regulated"))
        tools = [t for t in (item.get("tools") or []) if t in SAFE_TOOLS + ["delegate_task", "run_tests", "http_check"]]
        if regulated:
            tools = [t for t in tools if t in SAFE_TOOLS] or list(SAFE_TOOLS)
        agents.append(_agent(
            role_key, str(item.get("name") or title_en)[:80],
            str(item.get("title") or title_en)[:80], title_en,
            str(item.get("department") or "تخصصي")[:60],
            str(item.get("description") or "")[:600] + ((" " + REGULATED_DISCLAIMER) if regulated else ""),
            [str(s)[:60] for s in (item.get("skills") or [])][:8],
            tools=tools or WORK_TOOLS, regulated=regulated,
            reason=str(item.get("reason") or "")[:300],
        ))
    if not agents:
        raise ValueError("empty LLM plan")
    role_keys = {a.role_key for a in agents}
    tasks: list[TaskSpec] = []
    for index, item in enumerate((raw.get("tasks") or [])[:12]):
        role = re.sub(r"[^a-z0-9]+", "-", str(item.get("agent_role") or "").lower()).strip("-")
        if role not in role_keys:
            role = agents[min(index, len(agents) - 1)].role_key
        tasks.append(TaskSpec(
            key=str(item.get("key") or f"task-{index + 1}")[:40],
            title=str(item.get("title") or prompt[:80])[:160],
            description=str(item.get("description") or prompt)[:2000],
            agent_role=role,
            depends_on=tuple(str(d)[:40] for d in (item.get("depends_on") or [])),
            acceptance=str(item.get("acceptance") or "نتيجة موثقة قابلة للمراجعة")[:400],
        ))
    if not tasks:
        tasks = [TaskSpec("execute", prompt[:100], prompt, agents[0].role_key)]
    return GoalPlan(str(raw.get("title") or prompt[:80])[:160],
                    str(raw.get("summary") or "")[:400], agents, tasks,
                    regulated=any(a.regulated for a in agents), planner="llm")


async def plan_goal(prompt: str, *, llm_chat=None) -> GoalPlan:
    """Plan with the local LLM when configured/available; heuristic otherwise."""
    mode = os.getenv("GOAL_PLANNER", "auto").lower()
    if mode in {"llm", "auto"} and llm_chat is not None:
        try:
            reply = await llm_chat(
                "أنت مخطط أهداف. حوّل الهدف التالي إلى JSON فقط بالشكل: "
                '{"title":"...","summary":"...","agents":[{"name":"...","title":"...","title_en":"... Agent",'
                '"department":"...","description":"...","skills":["..."],"tools":["read_file","write_file"],'
                '"regulated":false,"reason":"..."}],"tasks":[{"key":"t1","title":"...","description":"...",'
                '"agent_role":"role-key","depends_on":[],"acceptance":"..."}]} '
                "الأدوار مفتوحة لأي مهنة يحتاجها الهدف (مبيعات، طبيب أشعة، محامٍ، معلم...). "
                "المهن المنظمة regulated=true وبأدوات مقيدة. الهدف: " + prompt
            )
            return _sanitize_llm_plan(json.loads(reply), prompt)
        except Exception:
            if mode == "llm":
                raise
    return HeuristicPlanner().plan(prompt)
