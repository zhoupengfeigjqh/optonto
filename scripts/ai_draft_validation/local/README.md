# AI 初稿本地验证

独立技术验证，限受控的自包含 RDF/XML 样例。未接入业务 API。构建需联网拉取公开源码、Maven 依赖和基础镜像，运行时只读标准输入，不挂载业务目录，不启动 HTTP 服务。两个引擎分开运行以隔离 Java 依赖。

在仓库根目录用 PowerShell 执行。构建需要 Git、Docker、Python，生成样例还需要 uv。

~~~powershell
$work = Join-Path $env:TEMP 'optonto-validator-src'
$cases = Join-Path $env:TEMP 'optonto-validator-cases'
python scripts/ai_draft_validation/local/build.py $work
uv run --no-project --with rdflib==7.1.4 --with pyparsing==3.2.3 python scripts/ai_draft_validation/test_draft.py --cases $cases
python scripts/ai_draft_validation/local/verify_local.py $cases
python scripts/ai_draft_validation/local/scan.py oops "$cases/demo.owl"
python scripts/ai_draft_validation/local/scan.py oops "$cases/demo.owl" 11
python scripts/ai_draft_validation/local/scan.py themis "$cases/demo.owl" 'Order type Class' 'Order subClassOf SchedTask'
~~~

- OOPS! 固定 11572ea6b31cba29dd3f8a443e24311652f059de，直接调用 Linter.partialExecution。无参数时显式传入 P02–08、P10–13、P19–22、P24–36、P38。禁止 P37（重定向）、P39（下载）、P40（TripleChecker）、P41（许可证服务）及其他未知编号。P38 只用文本分支。结果 checkers 表示调用范围，report.pitfalls 表示发现项。合成样例覆盖整组执行及 P11 缺陷定位，未逐项验证所有规则的检出率。
- Themis 固定 c0f0d9c8b79cdc23ab347c177f3863c012ee064f，直接调用 ThemisResultsGenerator，绕过联网 CLI。仅 Passed 表示该条测试通过。Absent 表示未找到目标关系，Undefined 表示术语未定义，均不可当作通过。测试参数只放合成表达式，命令行参数对本机管理员可见。
- 必须通过 scan.py 运行，Docker 默认网络不满足隔离要求。脚本关闭网络，禁止拉取镜像，限制资源。Java 17 的 SecurityManager 用于额外记录连接尝试，已被弃用，升级 JDK 时需重新验证。进程失败、超时或无有效报告均按未验证处理。不要将原始错误回传给业务用户。
- 构建跳过上游测试。首次实验使用固定提交的 Maven 构建产物打包。跨机器一键重建、真实用户输入安全审查、中文业务规则映射及平台集成仍待验证。旧 verify.ps1 保留用于对照联网 CLI，不用于执行本地引擎。

## 四引擎复测

在本目录执行。HermiT 1.3.8.4 和 OWLAPI 3.4.10 复用 Themis 镜像中的依赖，升级前须重跑用例。RDFLib 在本机解析合成 RDF/XML，其他三项在断网容器运行。以下命令无需调用模型。

~~~powershell
python -B verify_reasoner.py $cases
uv run --no-project --with rdflib==7.1.4 --with pyparsing==3.2.3 --with defusedxml==0.7.1 python -B report.py sample-deepseek.owl
~~~

可选执行经过配置的模型调用，向模型发送固定的合成问题和指定术语。输出文件必须尚不存在。

~~~powershell
../../../core-backend/.venv/Scripts/python.exe -B generate_sample.py "$env:TEMP/new-order.owl"
~~~

sample-deepseek.owl 和 sample-report.json 为一次真实调用及复测结果。只检查指定命名空间、两个类、关系方向和 CQ7 存在限制。默认预期不能推出强制关系，明确要求至少一个任务时加 --required。不能推出强制关系不保证存在可行的任务，也不代表任意自然语言需求已满足。OOPS! 建议需人工审阅，不能自动补充互斥或逆关系。

## 中文自主抽取实验

在本目录执行。前两条复用已保存的三组模型输出，第三条会调用项目配置的模型，输出目录必须尚不存在。

~~~powershell
uv run --no-project --with rdflib==7.1.4 --with pyparsing==3.2.3 python -X utf8 -B autonomous_check.py
uv run --no-project --with rdflib==7.1.4 --with pyparsing==3.2.3 python -X utf8 -B verify_autonomous.py
../../../core-backend/.venv/Scripts/python.exe -X utf8 -B extract_cases.py new-run
~~~

复测新结果时给 autonomous_check.py 追加 new-run 参数。验收集按 q1 至 q3 的顺序固定，只支持显式的单定义域、单值域对象关系。模型提供中文术语和最低数量标记，程序生成局部 IRI 并编译 OWL。人工预编的期望值只用于独立验收。覆盖按关系方向、术语精确匹配和存在限制推理判定，未覆盖别名、多义词及其他数量限制。自动处理仅增加关系注释，不根据工具告警推断业务约束。报告中的 themis 列出检查通过的类测试，findings 为 OOPS! 各规则发现数。

## 生产调度组合样例

在本目录执行下列命令复用已保存的真实模型输出，不需要调用模型。

~~~powershell
uv run --no-project --with rdflib==7.1.4 --with pyparsing==3.2.3 python -X utf8 -B verify_schedule.py
uv run --no-project --with rdflib==7.1.4 --with pyparsing==3.2.3 python -X utf8 -B schedule_check.py
~~~

extract_schedule.py 只向项目配置模型发送 8 条合成需求。首次输出 schedule.json 的三条属性均将“为”误作谓词。明确字段后得到 schedule-retry.json。验收以固定题号和 11 条人工期望为准，不支持任意文本的自动评分。仅对同一主体、谓词、客体及显式单层简称进行冲突识别。禁止规则单独出现也暂不编译。第 6、7 题留待业务确认，schedule-review.owl 仅为不含冲突关系的审阅稿。报告中 minimumOne 最后一列表示是否蕴含至少一个，false 不表示禁止。

## Optonto 设计页接入

本体构建 → AI 初稿。在线模式复用 config/config.yaml 的 models 首项和 config/.env 引用的密钥。未配置 Ollama 时只显示在线模型。按需在 config/.env 中同时添加 AI_DRAFT_OLLAMA_URL 和 AI_DRAFT_OLLAMA_MODEL，重启核心后端。地址填写服务根地址，例如宿主机进程使用 http://localhost:11434，Docker Desktop 容器访问宿主机使用 http://host.docker.internal:11434。只配置可信地址。Ollama 需要支持 /api/chat，不接收在线模型的密钥，调用失败不自动切换服务。

先准备本目录中的两个 offline 镜像，再构建前后端。核心后端通过已挂载的 Docker 套接字启动一次性断网检查容器。未安装 Docker CLI、缺少镜像或工具执行失败时，相应项显示未验证。未通过 HermiT 检查不提供 ZIP。业务人员仍需审阅语义。原始问题、模型抽取结果和报告保存在本体 ai_drafts 目录，原问题也会进入 ZIP 中的 report.md。

### 导入与审阅

上传预检每份最多 512 KiB，文本使用 UTF-8。问题支持 TXT、MD、含 question 列的 CSV 和 JSON 数组，去重后最多 30 题、每题最多 1000 字，输入框总计 6000 字。术语表、领域文档、约束文件按文本导入。参考本体支持 RDF/XML 和 Turtle，仅提取显式声明的类、对象属性和数据属性及其标签。不会自动导入实例或合并参考公理。合并后的辅助资料最多 16000 字，超限拒绝，不截断。生成前可检查或修改实际文本。原件不保留。

图只展示已编译的关系、属性与继承，标注原始题号。选择“不要求最低数量”只保留关系声明，不表示禁止。选择“至少一个”增加存在限制，选择“禁止”增加最大数量零限制。暂不确定的事实不会写入 OWL。同一主体与谓词有冲突时先核对全部来源；未解决的冲突题号保留在报告。改选后点击“修改后重新生成”，重新编译并验证，不再调用模型，不覆盖旧稿。修改问题重新提交则会调用模型。

### 任务恢复

生成任务在核心后端进程内调度，每个本体限一个活动任务，每进程最多两个并发。核心服务启动时重新调度待执行及运行中的任务。已存储抽取结果时直接从编译和检查继续；若中断发生在模型响应保存之前，恢复可能再次调用原模型并产生费用。取消会阻止后续结果发布，已发出的模型调用或检查可能继续执行。原始问题与辅助资料属于业务数据，禁止纳入 Git。下载包含问题和审阅信息，分享前请复核。
