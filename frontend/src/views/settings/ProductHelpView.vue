<template>
  <div class="page">
    <div class="page-header">
      <h2 class="page-title">帮助文档</h2>
      <el-button :icon="Guide" @click="reopenTour">重新打开首启引导</el-button>
      <el-button :icon="MagicStick" @click="activeTab = 'demo'">直接看 Demo 示例</el-button>
    </div>

    <div class="panel panel-pad">
      <el-tabs v-model="activeTab" type="border-card">
        <!-- ==================== 1. 产品介绍 ==================== -->
        <el-tab-pane label="产品介绍" name="intro">
          <div class="doc-body doc-body-wide">
            <h3 class="doc-h3">它是什么</h3>
            <p class="doc-p">
              <BrandName size="small" />（简称 AITP）是一款<strong>个人版的 AI 测试工作台</strong>：
              具有单用户、本地优先、离线可用、提示词工程管理，大模型调用数据脱敏特点。它把 AI 实验室、测试资产、执行轮次、缺陷、回归、准入、报告、
              知识库、自动化与运维配置收进同一条闭环，利用AI的LLM辅助测试工作，让一个版本从头到尾的测试过程快速高效的在同一台机器上完成、留痕、可复盘。
            </p>
            <div class="chain">
              <template v-for="(node, index) in LOOP_NODES" :key="node">
                <span class="chain__node">{{ node }}</span>
                <span v-if="index < LOOP_NODES.length - 1" class="chain__arrow">→</span>
              </template>
            </div>
            <p class="muted doc-p">中间随时可以把待办推进度挂进「任务清单」，长耗时操作交给「任务队列」。</p>

            <h3 class="doc-h3">闭环转起来之后：资产复利飞轮</h3>
            <p class="doc-p">
              这条链转完一圈，资产会自己「滚雪球」——产出入库、入库被执行、执行沉淀知识，下一轮生成时相关的资产又被装配进提示词。你用得越多，AI 越懂你的项目：
            </p>
            <div class="chain">
              <template v-for="(step, index) in FLYWHEEL_STEPS" :key="step.node">
                <span class="chain__node">{{ step.node }}</span>
                <span v-if="index < FLYWHEEL_STEPS.length - 1" class="chain__arrow">→</span>
              </template>
              <span class="chain__arrow">↺</span>
            </div>
            <table class="doc-table">
              <tbody>
                <tr v-for="step in FLYWHEEL_STEPS" :key="step.node">
                  <td class="col-fly">{{ step.node }}</td>
                  <td>{{ step.desc }}</td>
                  <td class="cell-where">{{ step.where }}</td>
                </tr>
              </tbody>
            </table>

            <h3 class="doc-h3">产品规模（可在代码里数出来的数字）</h3>
            <table class="doc-table stats-table">
              <tbody>
                <tr v-for="stat in PRODUCT_STATS" :key="stat.label">
                  <td class="stats-label">{{ stat.label }}</td>
                  <td class="stats-value">{{ stat.value }}</td>
                  <td>{{ stat.note }}</td>
                </tr>
              </tbody>
            </table>

            <h3 class="doc-h3">测试流程在哪里断，它就在哪里接上</h3>
            <table class="doc-table">
              <thead>
                <tr>
                  <th class="col-stage">环节</th>
                  <th>传统做法断在哪</th>
                  <th>断了之后实际会痛在哪</th>
                  <th>本产品的落点</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="point in PAIN_POINTS" :key="point.stage">
                  <td class="col-stage">{{ point.stage }}</td>
                  <td>{{ point.pain }}</td>
                  <td>{{ point.cost }}</td>
                  <td>
                    {{ point.aitp }}
                    <div class="cell-where">{{ point.where }}</div>
                  </td>
                </tr>
              </tbody>
            </table>

            <h3 class="doc-h3">谁适合用，谁不该用它</h3>
            <div class="aud-grid">
              <div class="panel aud-panel">
                <h4 class="doc-h4">适合</h4>
                <ul class="doc-ul">
                  <li v-for="item in AUDIENCE.fit" :key="item">{{ item }}</li>
                </ul>
              </div>
              <div class="panel aud-panel">
                <h4 class="doc-h4">不适合（这些需求请选组织级平台）</h4>
                <ul class="doc-ul">
                  <li v-for="item in AUDIENCE.unfit" :key="item">{{ item }}</li>
                </ul>
              </div>
            </div>

            <h3 class="doc-h3">运行形态</h3>
            <ul class="doc-ul">
              <!-- 正文含本机路径与命令的内联代码，数据在同目录 productHelpContent.ts 内静态维护 -->
              <li v-for="fact in RUNTIME_FACTS" :key="fact" v-html="fact" />
            </ul>

            <h3 class="doc-h3">和常见方案的差异</h3>
            <ul class="doc-ul">
              <li v-for="line in POSITIONING" :key="line">{{ line }}</li>
            </ul>
          </div>
        </el-tab-pane>

        <!-- ==================== 2. 主要功能 ==================== -->
        <el-tab-pane label="主要功能" name="features">
          <div class="doc-body doc-body-wide">
            <h3 class="doc-h3">按测试生命周期拆开</h3>
            <table class="doc-table">
              <thead>
                <tr>
                  <th class="col-stage">阶段</th>
                  <th>要回答的问题</th>
                  <th class="col-entries">用到的入口</th>
                  <th>产出物</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in LIFECYCLE" :key="row.phase">
                  <td class="col-stage">{{ row.phase }}</td>
                  <td>{{ row.question }}</td>
                  <td class="col-entries">{{ row.entries }}</td>
                  <td>{{ row.artifact }}</td>
                </tr>
              </tbody>
            </table>

            <h3 class="doc-h3 doc-h3-gap">与侧边导航一一对应</h3>
            <p class="doc-p">顺序即侧栏顺序：入口 → 智能辅助 → 待办 → 预案 → 资产 → 结论 → 手段 → 沉淀 → 配置 → 帮助。</p>
            <section v-for="group in FEATURE_GROUPS" :key="group.group" class="doc-group">
              <h4 class="doc-h4">{{ group.group }}</h4>
              <table class="doc-table">
                <thead>
                  <tr>
                    <th class="col-entry">入口</th>
                    <th class="col-path">路径</th>
                    <th>说明</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="item in group.entries" :key="item.entry + item.path">
                    <td class="col-entry">{{ item.entry }}</td>
                    <td class="col-path"><code class="text-mono">{{ item.path }}</code></td>
                    <!-- 说明含接口路径与文件名原文，数据在同目录 productHelpContent.ts 内静态维护 -->
                    <td v-html="item.desc" />
                  </tr>
                </tbody>
              </table>
            </section>
          </div>
        </el-tab-pane>

        <!-- ==================== 3. 价值点 ==================== -->
        <el-tab-pane label="价值点" name="value">
          <div class="doc-body doc-body-wide">
            <p class="doc-p">
              不写「更快更省」这类无法验证的话：每条价值点给出面向的角色、过去的成本、用了之后的差别，
              以及一次就能做完整的验证动作。
            </p>
            <section v-for="item in VALUE_ITEMS" :key="item.title" class="panel value-card">
              <h4 class="value-card__title">{{ item.title }}</h4>
              <p class="value-card__role">{{ item.role }}</p>
              <div class="value-card__rows">
                <div class="value-row">
                  <span class="value-row__label">过去</span>
                  <span class="value-row__text">{{ item.before }}</span>
                </div>
                <div class="value-row">
                  <span class="value-row__label">之后</span>
                  <span class="value-row__text">{{ item.after }}</span>
                </div>
                <div class="value-row">
                  <span class="value-row__label">怎么验</span>
                  <span class="value-row__text">{{ item.prove }}</span>
                </div>
              </div>
            </section>
          </div>
        </el-tab-pane>

        <!-- ==================== 4. 特色能力 ==================== -->
        <el-tab-pane label="特色能力" name="highlight">
          <div class="doc-body doc-body-wide">
            <p class="doc-p">这些能力组合在一起，是通用测试管理工具或单个大模型对话给不了的：</p>
            <section v-for="group in HIGHLIGHT_GROUPS" :key="group.group" class="doc-group">
              <h4 class="doc-h4">{{ group.group }}</h4>
              <div class="hl-grid">
                <div v-for="item in group.items" :key="item.title" class="panel hl-card">
                  <h5 class="hl-card__title">{{ item.title }}</h5>
                  <p class="hl-card__desc">{{ item.desc }}</p>
                  <p class="hl-card__edge">{{ item.edge }}</p>
                </div>
              </div>
            </section>
          </div>
        </el-tab-pane>

        <!-- ==================== 5. 使用说明 ==================== -->
        <el-tab-pane label="使用说明" name="guide">
          <div class="doc-body doc-body-wide">
            <h3 class="doc-h3">① 启动与停止</h3>
            <ol class="doc-ol">
              <li>Windows 双击 <code class="text-mono">start.bat</code>（或命令行执行）；macOS / Linux 运行 <code class="text-mono">./start.sh</code>。</li>
              <li>首次运行会创建 <code class="text-mono">.venv</code>、安装依赖、构建前端，随后自动打开 <code class="text-mono">http://127.0.0.1:8760</code>。</li>
              <li>脚本先检查端口：AITP 已在运行则直接打开页面；端口被其它程序占用会明确报错退出。可用参数：<code class="text-mono">--build</code>（强制重建前端）、<code class="text-mono">--reinstall</code>（重建虚拟环境）、<code class="text-mono">--no-browser</code>（不自动开浏览器）。</li>
              <li>停止服务：Windows <code class="text-mono">stop.bat</code>，macOS / Linux <code class="text-mono">./stop.sh</code>。</li>
              <li>升级：拉新代码后再跑一次 <code class="text-mono">start.bat --build</code>；数据库迁移在启动时按序自动执行，不需要手动跑 SQL。也可以在「帮助文档 → 版本迭代信息」点「检查更新」在线升级：git 拉取探测 Gitee master 版本，确认后 git 增量拉取（自带断点续传；本地有未提交改动会被拦下，不会被覆盖）并自动重建前端，重启应用生效（过程写 <code class="text-mono">logs/deploy.log</code>）。该功能依赖本机已安装 git；未安装或当前目录不是 git 仓库时会明确提示改用手动更新，不影响其他功能。</li>
              <li>首次启动（空数据库）首页会自动弹出四步引导：配置 AI 模型 → 载入示例项目 → 跑一次 AI 生成 → 看报告与追溯；可跳过，完成或跳过后不再自动弹出。存量数据库升级默认不弹引导。</li>
              <li>引导里的「载入示例项目」以追加方式注入 <code class="text-mono">DEMO-EC</code> 示例（需求 / 用例 / 缺陷 / 知识 / 报告，外加可执行的接口断言脚本 <code class="text-mono">AUTO-API-001</code>），只重建示例自身、不动既有数据；项目列表空态也能一键载入。</li>
              <li>想重看引导，点本页右上角「重新打开首启引导」即可回到首页重新弹出。</li>
            </ol>

            <h3 class="doc-h3">② 配置 AI 档案（设置 → AI 设置）</h3>
            <ol class="doc-ol">
              <li>新增供应商档案：填 base URL、模型与 API Key；Key 保存进操作系统密钥库，任何接口都不回传明文。</li>
              <li>调整档案优先级（数值越大越优先）；本地与云端档案混排，首选失败自动降级到下一候选。</li>
              <li>用「自检」做真实调用验证：返回 ✓/✗、延迟、回复片段与中文可操作提示；未保存的配置也能在弹窗底栏「测试大模型配置是否连通」直接自检。</li>
              <li>本地大模型：启动 <code class="text-mono">ollama serve</code> 后选 <code class="text-mono">ollama_native</code> 档案，「模型列表」可直接拉取本机模型。</li>
              <li>外发脱敏：在「外发脱敏」页签开启后，发往云端模型的内容默认替换手机号、身份证、邮箱、银行卡号、API Key 与口令；云端调用前的「数据外发确认」里勾「先检查数据是否脱敏」可预览本次正文。</li>
              <li>AI大模型成本与预算：页面下方实时显示今日 / 本月花费与调用次数；给云端档案配单价（每 1000 token 的微元数，1 元 = 1000000 微元）后按 token 折算金额，可设单次调用 token 上限与月预算做软提示（不拦截调用、不自动降级）。两个单价都留 0 就是未配价，此时只统计 token 不统计钱。本地（自托管）模型不产生云服务费，单价与套餐额度对它都不适用，列表只显示「本地模型 · 不计费」。</li>
              <li>不配任何模型也能用：能力会按本地规则降级并如实标注，不静默失败。也可让环境变量生效（参考 <code class="text-mono">.env.example</code>）。</li>
            </ol>

            <h3 class="doc-h3">③ 建项目、版本与功能点</h3>
            <ol class="doc-ol">
              <li>「测试资产 → 项目」新建项目，用顶栏的项目切换器切到当前项目——后续所有资产都挂在当前项目 + 版本下。</li>
              <li>「测试资产 → 版本」为项目建版本（版本名称与版本号分列维护）；版本被需求、用例、报告等引用时不能删，需先迁移或删除引用它的资产。</li>
              <li>「测试资产 → 功能点」维护功能点层级，最深三层（模块 → 子模块 → 功能），可为功能节点单独绑定 AI 能力与专属提示词。</li>
              <li>「执行与探索 → 执行环境 → 测试环境」登记 dev / test / staging 等环境档案；执行时以档案为唯一环境来源，连接信息加密只留本机、不会发给大模型，生产环境发起轮次前会二次确认。</li>
            </ol>

            <h3 class="doc-h3">④ 主流程：需求 → 知识沉淀</h3>
            <ol class="doc-ol">
              <li><strong>需求</strong>：在「测试资产 → 需求」录入或维护，关联模块与版本，状态在草稿 / 评审中 / 已通过 / 已实现 / 已否决之间流转；可用 AI「需求确认」先检查是否清晰可测。</li>
              <li><strong>测试点</strong>：AI 实验室 →「测试点脑图」从需求拆出大纲，可导出 <code class="text-mono">.xmind</code>。</li>
              <li><strong>用例</strong>：「用例生成」或「XMind 转用例」产出用例，产出区点「采纳为用例」落进「测试用例」，状态为「未执行」。采纳弹窗会按当前项目 + 功能点比对库内已有标题：疑似重复的行默认不勾选并标「疑似重复」标签（悬停看相似度与撞库来源），确认不是重复可点「一键恢复 N 条」勾回，底部「采纳 N 条」始终跟着实际勾选数走。</li>
              <li><strong>执行轮次</strong>：「测试预案 → 测试计划」建计划圈定用例，点「发起轮次」创建轮次（用例快照冻结、绑定环境，轮次状态为 待开始 / 执行中 / 已完成 / 已中止）；轮次详情逐条或批量录入通过 / 失败 / 阻塞 / 跳过，接口用例可「批量执行接口用例」，自动化脚本执行结果按用例编号或标签自动回写。已完成的轮次结果已冻结，不能再追加用例也不能再改结果，要重跑就另起一轮。</li>
              <li><strong>缺陷</strong>：轮次里的失败行点「提缺陷」，标题、步骤、实际结果自动预填并双向关联；缺陷按状态机流转（新建 → 已指派 → 已解决 → 待验证 → 关闭，可重新打开或拒绝），优先级分 P0–P3。</li>
              <li><strong>回归</strong>：「测试预案 → 回归清单」列表页只看全局（标题、版本、回归点进度、风险、状态），点标题或「明细」进入独立的清单页，地址可刷新、可分享。清单页分「基本信息 / 回归点 / 执行结论」三个页签：变更范围可「按项目版本带入」出草稿；回归点支持手工逐条写，也可「AI 生成回归点」先出草稿、预览后再选追加或替换，点采纳才落库；执行结果在行内选通过 / 失败 / 阻塞 / 跳过并填备注，改完即存，标「通过」缺证据时会先引导补证据。标为「自动」的回归点由服务端真跑（结论只认这次真实执行的结果与证据），整单状态（待补充 / 待执行 / 执行中 / 已完成）由回归点回推；「执行结论」页给执行覆盖率、自动项占比、自动项真跑率、证据齐全率与还差什么，用来回答「这份回归到底跑到了什么程度」。</li>
              <li><strong>准入</strong>：「质量结论 → 追溯与准入」查需求覆盖与遗留缺陷，切「发布准入」按阈值算机器结论与阻断原因，可先「预览结论」再点「留存准入记录」存档。</li>
              <li><strong>报告</strong>：「质量结论 → 测试报告」按实时数据生成草稿，补充章节后发布，导出 Markdown / HTML / PDF，或用「打印视图」直接出纸。</li>
              <li><strong>沉淀</strong>：有价值的产出点「加入知识库」进待审池，审核通过后成为正式条目，之后知识库问答助手能带着引用回答它。</li>
            </ol>

            <h3 class="doc-h3">⑤ 评测 AI 软件（AI 实验室 → AI 评测）</h3>
            <ol class="doc-ol">
              <li>先选项目，点「新建评测集」建一套金题集；可见性分私有 / holdout / 公开，holdout 只做无污染评估且禁止导出。</li>
              <li>「进入」后用「用例」页签维护题目：类别 golden / bad / adversarial / regression，严重级 S0–S2，断言覆盖必须包含、禁止包含、正则、长度、JSON 键、有据可依、端态、步数上限、最小期望、应拒答十类；导入先干跑预览，编号 EC-001 按集自增且不复用。</li>
              <li>「跑批」页签「发起跑批」选评测配置与判定器；回放模式逐条填输出与耗时即可走通，真跑则走 AI 档案。同一集 + 同版本 + 同配置重复提交按 run_key 复用，断点续跑只补未完成用例。</li>
              <li>跑完点「详情」：18 项指标（比率带 95% Wilson 区间）与逐条结果（输出、工具轨迹、召回文档、端态、Rubric 分项）；「质量」页签看覆盖率、冗余度、区分度与人机一致率。</li>
              <li>「门禁」页签「新建门禁」配阈值，再对已完成跑批点「求值」，在「门禁结论」里看 insufficient / warn / pass / fail 与未达标项清单；接 CI 时用 <code class="text-mono">eval_gate_cli</code> 的退出码判断。</li>
              <li>判结论前先看样本量：n&lt;30 只出逐条证据，n&lt;200 最多告警，n≥200 才判 pass / fail；只有 5 项预注册主指标能把结论打成 fail，其余越线只降为 warn。</li>
              <li>评测配置与判定器在「设置 → AI 设置 → AI 评测配置」统一维护：评测页点「AI 评测配置」直接跳过去，改完点「返回AI评测」回到刚才的页面。</li>
            </ol>

            <h3 class="doc-h3">⑥ 导入与导出</h3>
            <ul class="doc-ul">
              <li>用例支持 xlsx 导入：表头缺失整批拒绝并给行号；重复编号会提示「自动重排编号后导入」。</li>
              <li>「设置 → 测试文档模板」上传 docx / xlsx / csv / md / txt / json（≤5MB）即在本机解析出正文、列名与字体字号；原件留在本机可从「模板下载」列原样取回，换文件与删除模板会清掉旧原件，只上传没保存的文件在关闭弹窗后自动清理。</li>
              <li>需求、用例、缺陷、知识、任务清单等列表支持 CSV / JSON 导出，导出遵循列表当前筛选条件，不是全量。</li>
              <li>报告可导出 Markdown、HTML、PDF 三种文件，另有「打印视图」用于浏览器直接打印；趋势与版本对比插入章节后一并导出。</li>
              <li>列表页的筛选与分页写进地址栏，链接可直接分享，刷新后视图还原。</li>
            </ul>

            <h3 class="doc-h3">⑦ 备份与还原（设置 → 数据备份与还原）</h3>
            <ol class="doc-ol">
              <li>「立即备份」生成库快照（.db）；「立即整包备份」生成 zip，含库 + 附件 + 脚本 + 生成物 + 密钥引用 + 知识正文。</li>
              <li>可开启每天 / 每周自动整包备份：保留最近 1–90 份（默认 7 份），只清理最旧的自动备份；磁盘剩余低于保留空间（默认 512 MB，填 0 表示不检查）时跳过并告警。</li>
              <li>恢复自动先留 pre-restore 安全备份，就地生效无需重启；高版本 schema 的备份会被拒绝导入。</li>
              <li>换机迁移：资产都能恢复，只有 AI 密钥需要重新填一次（密钥绑定本机用户，这是安全设计）——到新机「设置 → AI 设置」重新「设置 Key」即可。</li>
            </ol>

            <h3 class="doc-h3">⑧ 用得顺的几个习惯</h3>
            <ul class="doc-ul">
              <li>一个版本开工前先在顶栏切好项目与版本筛选，之后列表、统计和采纳动作都跟这个口径走。</li>
              <li>AI 产出别急着采纳，先到「AI 实验室 → AI 记录 → 执行记录」看引用核对与风险点；涉及 P0/P1 或批准性结论的，按提示复核后再用。</li>
              <li>报告与轮次里失败样本的「查看证据」打开同一个抽屉：逐条看断言通过明细与附件快照；没有执行证据快照的样本通常是手工判定失败且没留痕，会明确提示而不是留空白。</li>
              <li>改过提示词正文后到「验证沙箱」跑一次全量验证，用夹具案例确认行为没漂移。</li>
              <li>批量执行、脚本、备份这类长耗时操作丢进「任务队列」，重启后排队任务继续、遗留的执行中状态会自动对账。</li>
              <li>顶栏调色盘有 10 套主题，深色三套适合长时间盯屏；主题与首页卡片布局记在浏览器本地，换机器需重设。</li>
            </ul>
          </div>
        </el-tab-pane>

        <!-- ==================== 6. Demo 示例 ==================== -->
        <el-tab-pane :label="`Demo 示例（${DEMO_CASES.length}）`" name="demo">
          <div class="doc-body doc-body-wide">
            <p class="doc-p">
              以下 {{ DEMO_CASES.length }} 个示例按场景域分组，均按真实界面的菜单名、按钮名与列名描述，可照着一步步走通；
              每个示例的「预期结果」就是它自己的验收标准。
            </p>
            <section v-for="scene in demoScenes" :key="scene.name" class="doc-group">
              <h4 class="scene-title">{{ scene.name }}</h4>
              <div v-for="demo in scene.items" :key="demo.title" class="panel demo-card">
                <h5 class="demo-card__title">示例 {{ demo.index }}：{{ demo.title }}</h5>
                <p class="doc-p demo-card__intro">{{ demo.intro }}</p>
                <h6 class="demo-card__sub">操作步骤</h6>
                <ol class="doc-ol">
                  <li v-for="step in demo.steps" :key="step">{{ step }}</li>
                </ol>
                <h6 class="demo-card__sub">预期结果</h6>
                <ul class="doc-ul">
                  <!-- 个别示例给出接口路径原文，数据在同目录 productHelpContent.ts 内静态维护 -->
                  <li v-for="expect in demo.expects" :key="expect" v-html="expect" />
                </ul>
              </div>
            </section>
          </div>
        </el-tab-pane>

        <!-- ==================== 7. 版本迭代信息 ==================== -->
        <el-tab-pane label="版本迭代信息" name="changelog">
          <div class="doc-body doc-body-wide">
            <div class="changelog-head">
              <p class="doc-p muted">按版本号倒序排列，记录每个版本交付的功能与工程改动；版本号与后端 APP_VERSION 对齐。</p>
              <el-button size="small" :icon="Refresh" :loading="updateChecking" @click="checkUpdate">检查更新</el-button>
            </div>
            <div v-for="release in sortedReleaseNotes" :key="release.version" class="release-note">
              <h4 class="doc-h4">{{ release.version }} <span class="muted">{{ release.date }}</span></h4>
              <ul class="doc-ul">
                <li v-for="item in release.items" :key="item">{{ item }}</li>
              </ul>
            </div>
          </div>
        </el-tab-pane>

        <!-- ==================== 8. 作者信息 ==================== -->
        <el-tab-pane label="作者信息" name="author">
          <div class="doc-body">
            <p class="doc-p">
              <BrandName size="small" /> 由个人独立设计与维护，定位为「测试工程师自己每天要用」的本地工具，
              功能取舍都服从这条闭环：<strong>一个版本能在本机从头到尾测完，并且拿得出证据</strong>。
            </p>
            <el-descriptions :column="1" border size="small" class="author-desc">
              <el-descriptions-item label="产品名称">
                <BrandName size="small" />（AITP）
              </el-descriptions-item>
              <el-descriptions-item label="产品定位">单用户、本地优先、离线可用的 AI 测试工作台</el-descriptions-item>
              <el-descriptions-item label="作者 / 维护者">mikiyi</el-descriptions-item>
              <el-descriptions-item label="应用版本">{{ appVersion }}（实时取自后端 <code class="text-mono">/health</code>，与 <code class="text-mono">backend/aitp/db/migrator.py</code> 的 APP_VERSION 一致）</el-descriptions-item>
              <el-descriptions-item label="后端技术栈">Python 3.11+ · Flask · SQLite（参数化仓储层）· SSE 流式输出</el-descriptions-item>
              <el-descriptions-item label="前端技术栈">Vue 3 + TypeScript · Element Plus · Pinia · ECharts · Vite</el-descriptions-item>
              <el-descriptions-item label="运行环境要求">Windows / macOS / Linux；Python 3.11+；Node.js 20+（仅首次构建前端需要）；现代浏览器</el-descriptions-item>
              <el-descriptions-item label="服务地址"><code class="text-mono">http://127.0.0.1:8760</code>（默认仅本机可访问）</el-descriptions-item>
              <el-descriptions-item label="数据位置">
                库 <code class="text-mono">data/aitp.db</code> · 知识 <code class="text-mono">knowledge/</code> · 备份 <code class="text-mono">data/backups/</code> · 密钥存操作系统密钥库
              </el-descriptions-item>
              <el-descriptions-item label="皮肤">内置 10 套主题（含黑 / 科技 / 工业 3 套深色），入口在顶栏</el-descriptions-item>
              <el-descriptions-item label="开源共建">
                欢迎开源社区的各位热心开发者——包括但不限于软件产品老师、软件开发老师、软件测试老师、软件运维老师——
                一起来找出产品缺陷与待改进之处，一起维护、补强产品功能，让
                <BrandName size="small" /> 日趋完善、好用。
              </el-descriptions-item>
              <el-descriptions-item label="联系与反馈">
                本产品未内置对外联系方式；问题反馈与需求建议请通过仓库 Issue 或维护者渠道提交。
              </el-descriptions-item>
            </el-descriptions>
            <p class="muted doc-p">
              本页为静态文档（仅应用版本实时取自 /health），正文数据集中在 <code class="text-mono">frontend/src/views/settings/productHelpContent.ts</code>；
              内容口径以 <code class="text-mono">frontend/src/router/menu.ts</code> 导航结构与后端能力目录为准，
              更深入的功能地图与安全边界说明见仓库根目录 <code class="text-mono">README.md</code> 与 <code class="text-mono">docs/</code> 目录。
            </p>
          </div>
        </el-tab-pane>
      </el-tabs>

      <el-dialog v-model="updateDialog" title="检查更新" width="520px" :close-on-click-modal="!updateBusy">
        <template v-if="updateInfo">
          <p v-if="!updateError" class="doc-p">
            当前最新版本是 <strong>v{{ updateInfo.latest }}</strong>，本机版本是 v{{ updateInfo.local }}
            （{{ updateInfo.branch || '当前分支' }}，落后 {{ updateInfo.behind }} 个提交），是否确认更新到最新版本？
          </p>
          <p v-if="!updateError" class="doc-p muted">
            更新走 git 增量拉取（自带断点续传），不会覆盖本地未提交改动；代码更新后前端自动重建，重启应用生效，过程写入 logs/deploy.log。
          </p>
          <el-alert v-if="updateError" type="warning" :closable="false" show-icon :title="updateError" />
          <el-progress
            v-if="updateBusy || updateStatus.phase === 'rebuilding'"
            :percentage="100"
            :indeterminate="true"
            :duration="2"
            :show-text="false"
          />
          <p v-if="updateStatus.message" class="doc-p muted">{{ updateStatus.message }}</p>
        </template>
        <template #footer>
          <el-button :disabled="updateBusy" @click="updateDialog = false">
            {{ updateStatus.phase === 'ready' || updateError ? '关闭' : '取消' }}
          </el-button>
          <el-button
            v-if="updateStatus.phase !== 'ready' && !updateError"
            type="primary"
            :loading="updateBusy"
            @click="startUpdate"
          >
            确认更新
          </el-button>
        </template>
      </el-dialog>
    </div>
  </div>
</template>

<script setup lang="ts">
/**
 * 「帮助文档」：静态文档页，仅作者信息页的应用版本实时取自 /health。
 * 正文数据与口径集中在同目录的 productHelpContent.ts，本文件只负责排版。
 */
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Guide, MagicStick, Refresh } from '@element-plus/icons-vue'
import { updateApi, type UpdateCheckResult, type UpdateStatusResult } from '@/api'
import { get } from '@/api/request'
import type { HealthStatus } from '@/api/types'
import BrandName from '@/components/BrandName.vue'
import type { DemoCase } from './productHelpContent'
import {
  AUDIENCE,
  DEMO_CASES,
  FEATURE_GROUPS,
  FLYWHEEL_STEPS,
  HIGHLIGHT_GROUPS,
  LIFECYCLE,
  LOOP_NODES,
  PAIN_POINTS,
  POSITIONING,
  PRODUCT_STATS,
  RELEASE_NOTES,
  RUNTIME_FACTS,
  VALUE_ITEMS,
} from './productHelpContent'

const activeTab = ref('intro')

const appVersion = ref('…')
onMounted(async () => {
  try {
    const health = await get<HealthStatus>('/health')
    appVersion.value = health.appVersion
  } catch {
    appVersion.value = '未知（后端未连接）'
  }
})

/** 回首启引导：重置服务端状态并弹引导（引导挂全局 AppLayout，自己会跳到第一步目标页）。 */
async function reopenTour(): Promise<void> {
  window.dispatchEvent(new CustomEvent('aitp:reopen-tour'))
}

// ---- 检查更新：git 探测 origin/master → 快进合并 → 后台重建，重启生效 ----
const updateChecking = ref(false)
const updateDialog = ref(false)
const updateInfo = ref<UpdateCheckResult | null>(null)
const updateBusy = ref(false)
const updateError = ref('')
const updateStatus = ref<UpdateStatusResult>({ phase: 'idle', message: '', version: '', updatedAt: '' })
let updateTimer: number | undefined

function stopUpdatePoll(): void {
  if (updateTimer !== undefined) {
    window.clearInterval(updateTimer)
    updateTimer = undefined
  }
}

async function checkUpdate(): Promise<void> {
  updateChecking.value = true
  updateError.value = ''
  updateStatus.value = { phase: 'idle', message: '', version: '', updatedAt: '' }
  try {
    const result = await updateApi.check()
    if (result.error) {
      ElMessage.error(result.error)
      return
    }
    if (!result.hasUpdate) {
      ElMessage.success(`当前已是最新版本 v${result.local}`)
      return
    }
    updateInfo.value = result
    updateDialog.value = true
    if (result.dirty.length) {
      const head = result.dirty.slice(0, 3).join('、')
      updateError.value = `本地有 ${result.dirty.length} 个未提交改动，无法一键更新；请先提交或暂存：${head}${result.dirty.length > 3 ? ' 等' : ''}`
    }
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '检查更新失败')
  } finally {
    updateChecking.value = false
  }
}

async function startUpdate(): Promise<void> {
  if (updateBusy.value) return
  updateBusy.value = true
  updateError.value = ''
  try {
    const result = await updateApi.apply()
    if (!result.applied) {
      updateError.value = result.error || '更新失败'
      updateBusy.value = false
      const files = (result.dirty ?? []).slice(0, 3).join('、')
      if (files) updateError.value += `（${files}${(result.dirty ?? []).length > 3 ? ' 等' : ''}）`
      return
    }
    updateStatus.value = { phase: 'rebuilding', message: '代码已更新，正在重建前端…', version: result.version || '', updatedAt: '' }
    stopUpdatePoll()
    updateTimer = window.setInterval(pollUpdate, 1200)
  } catch (err) {
    updateBusy.value = false
    updateError.value = err instanceof Error ? err.message : '启动更新失败'
  }
}

async function pollUpdate(): Promise<void> {
  try {
    const st = await updateApi.status()
    updateStatus.value = st
    if (st.phase === 'ready' || st.phase === 'error') {
      stopUpdatePoll()
      updateBusy.value = false
      if (st.phase === 'ready') ElMessage.success(st.message || '已更新，重启应用后生效')
      else ElMessage.error(st.message || '更新失败')
    }
  } catch {
    // 轮询偶发失败不打断，下一次继续
  }
}

onUnmounted(stopUpdatePoll)

/** 版本迭代按版本号倒序：去掉 v 前缀后按段数值比较，避免字典序把 v2.10.0 排到 v2.9.0 前面。 */
const sortedReleaseNotes = computed(() =>
  [...RELEASE_NOTES].sort((a, b) => {
    const partsA = a.version.replace(/^v/, '').split('.').map(Number)
    const partsB = b.version.replace(/^v/, '').split('.').map(Number)
    for (let i = 0; i < Math.max(partsA.length, partsB.length); i++) {
      const diff = (partsB[i] ?? 0) - (partsA[i] ?? 0)
      if (diff !== 0) return diff
    }
    return 0
  }),
)

type NumberedDemo = DemoCase & { index: number }

/** Demo 按场景域分组，序号沿用全局顺序，便于示例之间互相引用。 */
const demoScenes = computed(() => {
  const groups: { name: string; items: NumberedDemo[] }[] = []
  DEMO_CASES.forEach((demo, index) => {
    const item: NumberedDemo = { ...demo, index: index + 1 }
    const hit = groups.find((group) => group.name === demo.scene)
    if (hit) hit.items.push(item)
    else groups.push({ name: demo.scene, items: [item] })
  })
  return groups
})
</script>

<style scoped>
.changelog-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.changelog-head .doc-p {
  margin: 0;
}

.doc-body {
  max-width: 920px;
}

/* 表格类板块稍宽，避免说明列被挤到频繁换行 */
.doc-body-wide {
  max-width: 1120px;
}

.doc-h3 {
  margin: 20px 0 10px;
  font-size: 15px;
}

.doc-h3:first-child {
  margin-top: 0;
}

.doc-h3-gap {
  margin-top: 26px;
}

.doc-h4 {
  margin: 14px 0 6px;
  font-size: 14px;
}

.doc-p {
  margin: 0 0 10px;
  font-size: 13px;
  line-height: 1.8;
}

.doc-ul,
.doc-ol {
  margin: 0 0 12px;
  padding-left: 22px;
  font-size: 13px;
  line-height: 1.9;
}

.doc-ul code,
.doc-ol code {
  color: var(--aitp-text);
}

.doc-group {
  margin-bottom: 18px;
}

/* 闭环链 */
.chain {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin: 12px 0;
}

.chain__node {
  padding: 4px 12px;
  border: 1px solid var(--aitp-border);
  border-radius: 999px;
  background: var(--aitp-primary-soft);
  font-size: 12px;
  color: var(--aitp-text);
}

.chain__arrow {
  font-size: 12px;
  color: var(--aitp-text-weak);
}

/* 表格 */
.doc-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  line-height: 1.7;
  table-layout: fixed;
}

.doc-table th,
.doc-table td {
  padding: 8px 10px;
  border: 1px solid var(--aitp-border);
  text-align: left;
  vertical-align: top;
  word-break: break-word;
}

.doc-table th {
  background: var(--aitp-subtle);
  font-weight: 600;
}

.doc-table td {
  color: var(--aitp-text);
}

.doc-table td code {
  color: var(--aitp-text);
}

.col-entry {
  width: 168px;
}

.col-path {
  width: 168px;
}

.col-stage {
  width: 76px;
}

/* 飞轮环节列：节点名最长 7 字，比 PAIN_POINTS 的两字环节宽 */
.col-fly {
  width: 132px;
}

.col-entries {
  width: 240px;
}

.cell-where {
  margin-top: 6px;
  font-size: 12px;
  color: var(--aitp-primary);
}

/* 产品规模表 */
.stats-table td {
  border-left: none;
  border-right: none;
}

.stats-table tr:first-child td {
  border-top: none;
}

.stats-label {
  width: 200px;
  color: var(--aitp-text-weak);
}

.stats-value {
  width: 200px;
  font-weight: 600;
  color: var(--aitp-primary);
}

/* 适合 / 不适合 */
.aud-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
  gap: 12px;
  margin-bottom: 12px;
}

.aud-panel {
  padding: 10px 14px;
}

.aud-panel .doc-ul {
  margin-bottom: 0;
}

/* 价值点卡片 */
.value-card {
  padding: 12px 14px;
  margin-bottom: 12px;
}

.value-card__title {
  margin: 0 0 2px;
  font-size: 14px;
  color: var(--aitp-primary);
}

.value-card__role {
  margin: 0 0 8px;
  font-size: 12px;
  color: var(--aitp-text-weak);
}

.value-card__rows {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.value-row {
  display: flex;
  gap: 8px;
  font-size: 13px;
  line-height: 1.8;
}

.value-row__label {
  flex: 0 0 52px;
  font-size: 12px;
  color: var(--aitp-text-weak);
}

.value-row__text {
  flex: 1;
  color: var(--aitp-text);
}

/* 特色能力卡片 */
.hl-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: 12px;
}

.hl-card {
  padding: 12px 14px;
}

.hl-card__title {
  margin: 0 0 6px;
  font-size: 13px;
  color: var(--aitp-primary);
}

.hl-card__desc {
  margin: 0;
  font-size: 12px;
  line-height: 1.8;
  color: var(--aitp-text);
}

.hl-card__edge {
  margin: 8px 0 0;
  padding-top: 8px;
  border-top: 1px dashed var(--aitp-border);
  font-size: 12px;
  line-height: 1.7;
  color: var(--aitp-text-weak);
}

/* Demo 卡片 */
.scene-title {
  margin: 18px 0 8px;
  font-size: 14px;
  color: var(--aitp-primary);
}

.demo-card {
  padding: 14px 16px;
  margin-bottom: 14px;
}

.demo-card__title {
  margin: 0 0 8px;
  font-size: 14px;
}

.demo-card__intro {
  color: var(--aitp-text-weak);
}

.demo-card__sub {
  margin: 10px 0 4px;
  font-size: 12px;
  color: var(--aitp-text-weak);
  font-weight: 600;
}

/* 版本迭代信息 */
.release-note {
  padding: 10px 0;
  border-bottom: 1px dashed var(--aitp-border);
}

.release-note:last-child {
  border-bottom: none;
}

/* 作者信息 */
.author-desc {
  margin: 12px 0;
}
</style>
