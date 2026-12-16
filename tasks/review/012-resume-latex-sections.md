repo: https://github.com/anything051/EnterpriseAgent.git
branch: sol/resume-latex-sections
base: course-rag/evidence-eval-review
timeout_hours: 1
level: L0

# 简历 LaTeX 段落：交付审查

交付文件已写入任务工作区；commit 被文件系统沙箱阻塞，等待 runner 收集提交。本任务没有推送、没有合并。

## 交付

- [resume-sections.tex](../../career/resume-sections.tex)：CourseRAG 毕设一句/三条/展开档，EnterpriseAgent 项目段及技能段。只含可粘贴正文与注释，没有完整简历或模板专用宏。
- [resume-sections.md](../../career/resume-sections.md)：五个段落的 JD 能力、追问及仓库证据；保留 AI 完成核心设计、实现、实验和用户提供需求范围的分工。
- [交接记录与贡献账本](../../docs/handoff/V1.2.md)。分支基线为 81b2f48。

## 数字与边界

- 150 题是 AI 合成/规则标注数据规模，按 120 开发、30 锁定测试划分；没有将数据规模描述为模型成绩。只核对数据集说明和既有交接，不读取锁定题目、标签或语料内容，也未运行这些题目。[数据集说明](../../data/course_rag/evaluation/v0.4.1/README.md)
- 90 项常规测试、11/11 双应用端到端、6/6 双库恢复是 V1.0 历史验收，非本次重跑或当前全量回归。[历史发布报告](../../docs/evaluation_runs/release/v1.0.0/report.md)
- 真实模型 A–D、拒答准确率/改进幅度仅保留在注释 TODO，未进入可见 LaTeX 正文。离线替身消融的分数没有进入简历。
- 未生成完整简历；A4 蓝色模板中的实际一行/三行/半页布局、字体、间距均未核实。应用测试、真实模型、LaTeX 编译本次未执行，任务卡未指定测试命令。

## 实测静态检查

使用 Python 3.13.13 的 pathlib/re 检查 TeX 分档、列表和花括号、注释 TODO、全部新 Markdown 的本地链接和行尾空白；不依赖模型或数据库。下面是实际执行的可复现命令。

## 提交阻塞

实际执行 git add（两份 career 文件与 handoff），退出码 128：

```text
fatal: Unable to create '/Users/anything/agent-work/EnterpriseAgent/.git/worktrees/wt-012-resume-latex-sections/index.lock': Operation not permitted
```

沙箱只允许读取 Git 元数据且 approval_policy=never，不能提权或绕过；未创建 commit，没有提交号。四份新增文档留给 runner 收集。本执行方未推送；合并仍需用户另行授权。

## 静态检查复现命令

```sh
python - <<'PY'
from pathlib import Path
import json, re
files = [Path(p) for p in ['career/resume-sections.tex', 'career/resume-sections.md', 'docs/handoff/V1.2.md', 'tasks/review/012-resume-latex-sections.md']]
tex = files[0].read_text()
visible = '\n'.join(line for line in tex.splitlines() if not line.lstrip().startswith('%'))
assert all(label in tex for label in ['1 行版', '3 行版', '半页版', 'EnterpriseAgent', '技能段'])
assert tex.count('% TODO:') == 2
assert tex.count(r'\begin{itemize}') == tex.count(r'\end{itemize}') == 2
assert not re.search(r'A--D|真实模型|拒答(?:原因)?准确率', visible)
assert not re.search(r'\\(?:documentclass|usepackage|begin\{document\}|end\{document\})', visible)
balance = 0
for char in visible:
    balance += (char == '{') - (char == '}')
    assert balance >= 0
assert balance == 0
counts = {}
for path in files:
    content = path.read_text()
    assert content.endswith('\n') and all(line == line.rstrip() for line in content.splitlines()), path
    assert path.stat().st_size < 32768, path
    assert not re.search(r'sk-[A-Za-z0-9_-]{20,}|AKIA[A-Z0-9]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----', content), path
    if path.suffix == '.md':
        links = re.findall(r'\[[^\]]+\]\(([^)]+)\)', content)
        for target in links:
            resolved = (path.parent / target.split('#')[0]).resolve()
            assert resolved.is_relative_to(Path.cwd()) and resolved.exists(), (path, target)
        counts[str(path)] = len(links)
print('PASS: 3 CourseRAG tiers; 2 balanced itemize blocks; balanced braces; 2 comment-only TODOs; no full resume.')
print('PASS: no unverified A-D/refusal metrics in visible TeX.')
print('PASS: local links ' + json.dumps(counts, ensure_ascii=False) + '; total=' + str(sum(counts.values())))
print('PASS: 4 text files; no trailing whitespace; each below 32 KiB; secret-pattern scan: 0 matches.')
PY
```

实测输出：

```text
PASS: 3 CourseRAG tiers; 2 balanced itemize blocks; balanced braces; 2 comment-only TODOs; no full resume.
PASS: no unverified A-D/refusal metrics in visible TeX.
PASS: local links {"career/resume-sections.md": 26, "docs/handoff/V1.2.md": 8, "tasks/review/012-resume-latex-sections.md": 5}; total=39
PASS: 4 text files; no trailing whitespace; each below 32 KiB; secret-pattern scan: 0 matches.
```

逐文件 diff 检查初次发现 resume-sections.md 文件末尾多余空行，已去除后重检。

最终逐文件执行 git diff --no-index --check -- /dev/null <新增文件>：四份文件均无空白错误输出。新增文本各小于 32 KiB，没有数据、模型或构建产物。
