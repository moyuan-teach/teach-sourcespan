"""按章节运行本地练习，完整验收沿用 verify.py 的评分和报告。"""
import argparse
from importlib.util import find_spec
import os
from pathlib import Path
import subprocess
import sys

import verify

ROOT = Path(__file__).resolve().parent.parent
CHAPTERS = (
    ("语料与权限边界", "src/models.py",
     "user_specific_acl",
     "比较不同身份能读取的文档，确认语料与权限边界。"),
    ("分块与来源追踪", "src/chunker.py",
     "chunker",
     "在原文中定位首个失败片段，检查偏移与重叠边界。"),
    ("权限与混合检索", "src/retriever.py",
     "tokenizer or acl_enforced or user_specific_acl or hybrid_retrieval or retrieval_deduplicates",
     "先检查分词，再比较同一问题在不同身份下的候选文档。"),
    ("引用与拒答判断", "src/citation.py",
     "prompt_injection or low_confidence or citation_verifier",
     "追踪引用标签与检索证据，确认不可信输入没有改变权限。"),
    ("快照与请求追踪", "src/assistant.py",
     "atomic_snapshot or trace_record",
     "比较替换语料前后的结果，并查看失败请求的追踪记录。"),
    ("验收与交付报告", "verify.py",
     "verify_script",
     "核对评分项与测试数，报告格式通过后仍需全量验收。"),
    ("检索与时延评测", "src/benchmark.py",
     "benchmark",
     "用同一组样本分别核对召回、排序和尾部延迟。"),
    ("故障与快照回滚", "src/chaos_guard.py",
     "chaos",
     "观察异常发生前后的可见文档和快照版本。"),
)
# 评分维度会跨章，按原报告的 ID 查询复习范围。
REVIEW = {
    "chunking-provenance": ("分块与来源", "02、03"),
    "acl-hybrid-retrieval": ("权限与检索", "03、07、08"),
    "citation-grounding-refusal": ("引用与拒答", "04、07"),
    "observability-snapshot": ("追踪与快照", "05、06、08"),
}
STEPS = [str(i) for i in range(1, len(CHAPTERS) + 1)] + ["all"]


def show_report(target):
    name = "verification-report.json" if target == "starter" else "verification-report.reference.json"
    report = verify.run_verification(ROOT / name, target=target)
    state = "通过" if report["passed"] else "未通过"
    print(f"\n  验收{state}    {report['score']:g} / 100 分    {report['passed_tests']}/{report['total_tests']} 项通过")
    retry = None
    for row in report["rubric_results"]:
        title, chapters = REVIEW.get(row["id"], (row["id"], ""))
        if not row["passed"] and not retry and chapters:
            retry = int(chapters.split("、")[0])
        passed, total = row["passed_tests"], row["total_tests"]
        bar = round(12 * passed / total) if total else 0
        status = "通过" if row["passed"] else "复查" if total else "缺项"
        print(f"  {status}  {'█' * bar}{'░' * (12 - bar)}  {passed:2}/{total:<2}  {title}  {chapters}")
    print(f"\n  {name}  ·  行末为对应章号")
    if report["collected_tests"] < report["expected_min_tests"]:
        print("  测试未完整运行，请查看报告中的 stdout_tail 排查环境或导入错误。")
    elif not report["passed"] and retry:
        print(f"  从首个待复查维度开始  python3 starter/guide.py {retry} --target {target}")
        print("  可按右侧章号逐项排查。若报 NotImplementedError，请先补齐相关 TODO。")
    return 0 if report["passed"] else 1


def check(chapter, target):
    title, path, selector, hint = CHAPTERS[chapter - 1]
    print(f"\n  {chapter:02}  {title}  ·  {target}/{path}\n  {hint}\n", flush=True)
    if chapter == 1 and target == "starter":
        from check_ch1 import main as check_corpus

        return check_corpus()
    env = dict(os.environ, MOYUAN_TEST_TARGET=target)
    env.pop("MOYUAN_IN_VERIFY", None)
    env.pop(verify.PROJECT_SLUG.upper().replace("-", "_") + "_SRC_DIR", None)
    cmd = [sys.executable, "-m", "pytest", f"tests/{verify.TEST_FILENAME}", "-k", selector, "-xq", "--tb=short"]
    return subprocess.run(cmd, cwd=ROOT, env=env).returncode


def main():
    parser = argparse.ArgumentParser(description="Evidence RAG · 运行单章测试或完整验收")
    parser.add_argument("step", nargs="?", choices=STEPS, type=lambda s: s.lstrip("0"))
    parser.add_argument("--target", choices=["starter", "reference"], default="starter")
    args = parser.parse_args()
    print(f"\n  Evidence RAG    /    {args.target}\n  文档 → 分块 → 权限过滤 → 混合检索 → 引用核验 → 回答")
    if not (ROOT / args.target).is_dir() or not (ROOT / "tests" / verify.TEST_FILENAME).is_file():
        parser.error(f"请确认同一项目下包含 {args.target}/ 和 tests/。学员包请选择 starter。")
    step = args.step
    if not step:
        print(f"\n  章节  学习目标        代码位置（{args.target}/）")
        for i, (title, path, _, _) in enumerate(CHAPTERS, 1):
            print(f"   {i:02}   {title}    {path}")
        suffix = " --target reference" if args.target == "reference" else ""
        print(f"\n  python3 starter/guide.py 2{suffix}    检查第 2 章")
        print(f"  python3 starter/guide.py all{suffix}  完整验收并写入报告")
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            return 0
        try:
            step = input("\n  选择 1–8 或 all，回车退出 › ").strip()
        except (EOFError, KeyboardInterrupt):
            return 0
        if not step:
            return 0
        step = step.lstrip("0")
        if step not in STEPS:
            parser.error("请输入 1 至 8 的章号或 all。")
    if find_spec("pytest") is None:
        parser.error("当前环境缺少 pytest，请使用 python3 -m pip install pytest 安装。")
    if step == "all":
        return show_report(args.target)
    result = check(int(step), args.target)
    print("\n  单章检查通过，请在交付前运行 all。" if not result else "\n  请从首个报错位置开始复查，然后重跑本章。")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
