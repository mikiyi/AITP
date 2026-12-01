<template>
  <div class="page">
    <div class="page-header">
      <h2 class="page-title">AI 流水线</h2>
      <div class="toolbar" style="margin: 0">
        <ProjectSwitcher />
        <el-radio-group v-model="mode" size="default">
          <el-radio-button value="free">自由编排</el-radio-button>
          <el-radio-button value="requirement">需求→用例</el-radio-button>
        </el-radio-group>
        <template v-if="mode === 'free'">
          <el-button :icon="MagicStick" @click="generateFromPreflight">预检生成步骤</el-button>
          <el-button :icon="FolderAdd" :disabled="!steps.length" @click="openSaveEntry">
            保存为编排
          </el-button>
          <el-button :icon="RefreshLeft" @click="resetSteps">清空</el-button>
          <el-switch
            v-model="continueOnError"
            active-text="失败继续"
            inactive-text="失败中断"
            inline-prompt
            style="margin: 0 8px"
          />
          <el-button type="primary" :icon="Promotion" :loading="running" @click="run">
            顺序执行
          </el-button>
          <el-button v-if="running" type="warning" :icon="CircleClose" :loading="stopping" @click="stop">
            停止
          </el-button>
        </template>
      </div>
    </div>

    <template v-if="mode === 'free'">
    <el-alert
      type="info"
      show-icon
      :closable="false"
      class="pipeline-alert"
      title="多个入口按顺序跑成一个流水线：父任务串起子任务，每步都留轨迹，失败可选择继续或中断。"
    />

    <div class="pipeline-layout">
      <div class="pipeline-left">
        <div class="panel panel-pad">
          <h3 class="section-title">
            已保存编排
            <el-tag size="small" effect="plain">{{ entries.length }}</el-tag>
            <el-button link type="primary" class="saved-panel__refresh" :loading="entriesLoading" @click="loadEntries">
              刷新
            </el-button>
          </h3>
          <div class="toolbar saved-panel__filters">
            <el-input v-model="entryKeyword" placeholder="搜索编排名称 / 编号" clearable style="width: 180px" />
            <el-select v-model="entryStatus" placeholder="状态" clearable style="width: 110px">
              <el-option label="草稿" value="draft" />
              <el-option label="已发布" value="published" />
              <el-option label="已归档" value="archived" />
            </el-select>
          </div>
          <div v-loading="entriesLoading" class="saved-entry-list">
            <div
              v-for="entry in filteredEntries"
              :key="entry.id"
              class="saved-entry"
              :class="{ 'is-active': loadedEntry?.id === entry.id }"
            >
              <div class="saved-entry__main">
                <span class="saved-entry__name">{{ entry.name }}</span>
                <span class="muted saved-entry__meta">
                  {{ entry.workflow?.length ?? 0 }} 步 · v{{ entry.version }} ·
                  {{ entryStatusText(entry.status) }}
                </span>
              </div>
              <div class="saved-entry__actions">
                <el-button link type="primary" :disabled="entry.status === 'published'" @click="loadEntry(entry)">载入</el-button>
                <el-button link :disabled="entry.status === 'published'" @click="publishEntry(entry)">
                  发布
                </el-button>
                <el-button link type="primary" @click="copyEntry(entry)">复制</el-button>
                <el-button link type="danger" :disabled="entry.status === 'published'" @click="removeEntry(entry)">删除</el-button>
              </div>
            </div>
            <span v-if="!filteredEntries.length && !entriesLoading" class="muted saved-panel__empty">
              还没有保存的编排；配好步骤后点「保存为编排」
            </span>
          </div>
          <p class="muted saved-panel__hint">
            草稿可载入继续改参数再执行；发布即终态，锁定编辑与删除，如需调整请新建编排。
          </p>
        </div>

        <div class="panel panel-pad" :class="{ 'steps-fullscreen': stepsFullscreen }">
          <h3 class="section-title">
            执行步骤
            <el-tag size="small" effect="plain">{{ steps.length }} 步</el-tag>
            <el-tag v-if="loadedEntry" size="small" type="success" effect="plain">
              来自「{{ loadedEntry.name }}」
            </el-tag>
            <el-button
              link
              type="primary"
              class="steps-fullscreen-toggle"
              :icon="stepsFullscreen ? Close : FullScreen"
              @click="stepsFullscreen = !stepsFullscreen"
            >
              {{ stepsFullscreen ? '退出全屏' : '全屏编辑' }}
            </el-button>
          </h3>

          <el-alert
            v-if="preflightText"
            class="pipeline-task-brief"
            type="info"
            :closable="false"
            show-icon
            title="本次任务"
            :description="preflightText"
          />

          <div v-if="preflight || steps.length" class="preflight-box">
            <div class="preflight-box__head">
              <span>预检结论</span>
              <div class="preflight-box__actions">
                <el-button link type="primary" :loading="checking" @click="recheck">重新预检</el-button>
                <el-tag v-if="preflight" size="small" :type="preflight.ready ? 'success' : 'warning'">
                  {{ preflight.ready ? '可执行' : '有阻断项' }}
                </el-tag>
              </div>
            </div>
            <template v-if="preflight">
              <el-progress
                :percentage="preflight.overallCompleteness * 100"
                :format="percentText"
                :stroke-width="10"
                :status="preflight.ready ? 'success' : 'exception'"
              />
              <ul class="preflight-box__list">
                <li v-for="task in preflight.tasks" :key="task.capability">
                  <strong>{{ task.label }}</strong>
                  <span class="muted">完整度 {{ percentText(task.completeness * 100) }}</span>
                  <el-tag size="small" effect="plain">{{ task.role === 'primary' ? '主任务' : '辅助' }}</el-tag>
                  <span v-if="task.missing.length" class="missing">
                    缺：{{ missingLabels(task.capability, task.missing) }}
                  </span>
                </li>
              </ul>
            </template>
            <p v-else class="muted preflight-box__hint">点「重新预检」看当前步骤还缺什么</p>
          </div>

          <el-empty v-if="!steps.length" description="还没有步骤，点「预检生成步骤」或「添加步骤」" :image-size="70" />

          <div v-for="(step, index) in steps" :key="step.key" class="step-card">
            <div class="step-card__head">
              <el-tag size="small" type="info">第 {{ index + 1 }} 步</el-tag>
              <el-select
                v-model="step.capability"
                placeholder="选择能力"
                style="width: 190px"
                @change="onCapabilityChange(step)"
              >
                <el-option
                  v-for="item in labStore.capabilities"
                  :key="item.code"
                  :label="item.label"
                  :value="item.code"
                />
              </el-select>
              <el-input v-model="step.name" placeholder="步骤名" style="flex: 1; min-width: 120px" />
              <el-button text :icon="Top" :disabled="index === 0" @click="move(index, -1)" />
              <el-button
                text
                :icon="Bottom"
                :disabled="index === steps.length - 1"
                @click="move(index, 1)"
              />
              <el-button text type="danger" :icon="Delete" @click="removeStep(index)" />
            </div>

            <div class="step-card__body">
              <el-form label-width="110px" label-position="right" size="small">
                <el-form-item v-for="name in requiredOf(step)" :key="`r-${name}`" :label="variableLabel(step.capability, name)">
                  <el-input
                    v-model="step.variables[name]"
                    type="textarea"
                    :rows="stepsFullscreen ? 6 : 3"
                    :placeholder="textareaHint(`请输入${variableLabel(step.capability, name)}（必填）`)"
                  />
                </el-form-item>
                <el-form-item v-for="name in optionalOf(step)" :key="`o-${name}`" :label="variableLabel(step.capability, name)">
                  <el-input
                    v-model="step.variables[name]"
                    :placeholder="`可选：${variableLabel(step.capability, name)}`"
                  />
                </el-form-item>
                <el-form-item label="功能点">
                  <el-select v-model="step.moduleId" clearable placeholder="继承全局功能点" style="width: 100%">
                    <el-option
                      v-for="item in labStore.moduleOptions"
                      :key="item.id"
                      :label="item.path"
                      :value="item.id"
                    />
                  </el-select>
                </el-form-item>
              </el-form>
            </div>
          </div>

          <el-button :icon="Plus" plain class="add-step" @click="addStep()">添加步骤</el-button>
        </div>
      </div>

      <div class="panel panel-pad">
        <h3 class="section-title">
          执行轨迹
          <el-tag v-if="result" size="small" effect="plain">{{ statusText(result.status) }}</el-tag>
        </h3>

        <el-alert
          v-if="runError"
          type="error"
          show-icon
          :closable="false"
          class="pipeline-run-error"
          :title="`本次执行失败：${runError}`"
          description="上次执行轨迹已清空，下方不会混入历史结果。修正参数后可点击重试。"
        >
          <el-button type="primary" size="small" :disabled="running" @click="run">重试本次执行</el-button>
        </el-alert>

        <el-table v-if="result" :data="result.steps" border size="small">
          <el-table-column prop="order" label="#" width="52" align="center" />
          <el-table-column prop="stepName" label="步骤" min-width="150" />
          <el-table-column prop="label" label="能力" width="130" />
          <el-table-column label="状态" width="90">
            <template #default="scope">
              <el-tag size="small" :type="statusTagType(scope.row.status)">
                {{ statusText(scope.row.status) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="model" label="模型" width="130">
            <template #default="scope">
              <span class="muted">{{ scope.row.model || '-' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="耗时" width="86" align="right">
            <template #default="scope">{{ scope.row.latencyMs ?? '-' }}</template>
          </el-table-column>
          <el-table-column label="说明" min-width="220">
            <template #default="scope">
              <span class="muted">{{ scope.row.errorMessage || scope.row.summary || '-' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="下一步" width="120" fixed="right">
            <template #default="scope">
              <el-button
                v-if="scope.row.recordId && scope.row.status === 'success'"
                link
                type="primary"
                :icon="View"
                @click="openStepResult(scope.row)"
              >
                处理产出
              </el-button>
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
        </el-table>
        <el-empty v-else description="尚未执行" :image-size="80" />

        <div v-if="result" class="pipeline-output">
          <div class="pipeline-output__head">
            <span class="section-title" style="margin: 0">汇总产出</span>
            <el-button link type="primary" @click="copyOutput">复制</el-button>
          </div>
          <pre class="output-pre">{{ result.output || '（无产出）' }}</pre>
          <el-alert
            v-if="result.errorMessage"
            type="danger"
            show-icon
            :closable="false"
            :title="result.errorMessage"
          />
          <el-button
            v-if="moduleSettingsModuleId"
            class="pipeline-module-settings"
            type="primary"
            :icon="Setting"
            @click="openModuleSettings"
          >
            马上去模块管理做设置
          </el-button>
        </div>
      </div>
    </div>
    </template>

    <template v-else>
      <el-alert
        type="info"
        show-icon
        :closable="false"
        class="pipeline-alert"
        title="固定模板：六维需求评审 → 测试点拆解 → 用例生成 → 覆盖审计；模型跑完先进人工审核，采纳后才写入功能点与正式用例。"
      />
      <div class="req-layout">
        <div class="req-left">
          <div class="panel panel-pad">
            <h3 class="section-title">发起需求→用例流水线</h3>
            <el-form label-width="84px" label-position="right">
              <el-form-item label="需求" required>
                <el-select
                  v-model="selectedRequirementId"
                  filterable
                  placeholder="选择当前项目下的需求"
                  :loading="requirementsLoading"
                  style="width: 100%"
                >
                  <el-option
                    v-for="item in requirementOptions"
                    :key="item.id"
                    :label="`${item.reqNo} ${item.title}`"
                    :value="item.id"
                  >
                    <span class="req-option__label">{{ item.reqNo }} {{ item.title }}</span>
                    <el-tag size="small" effect="plain" class="req-option__tag">
                      {{ requirementStatusText(item.status) }}
                    </el-tag>
                  </el-option>
                </el-select>
              </el-form-item>
              <el-form-item label="覆盖门禁">
                <el-radio-group v-model="gateMode">
                  <el-radio-button value="warn">仅告警</el-radio-button>
                  <el-radio-button value="block">不过即失败</el-radio-button>
                </el-radio-group>
              </el-form-item>
              <el-form-item label="用例类型">
                <el-select
                  v-model="caseTypes"
                  multiple
                  collapse-tags
                  collapse-tags-tooltip
                  placeholder="用例类型"
                  style="width: 100%"
                >
                  <el-option
                    v-for="opt in caseTypeOptions"
                    :key="opt.value"
                    :label="opt.label"
                    :value="opt.value"
                  />
                </el-select>
              </el-form-item>
              <el-form-item label="用例数量">
                <el-input-number v-model="caseCount" :min="1" :max="50" :step="1" />
              </el-form-item>
              <el-form-item>
                <el-button
                  type="primary"
                  :icon="Promotion"
                  :loading="starting"
                  :disabled="!selectedRequirementId"
                  @click="startRequirementPipeline"
                >
                  开始生成
                </el-button>
              </el-form-item>
            </el-form>
            <p class="muted req-tip">
              覆盖审计为本地确定性计算，不烧模型额度；草稿阶段不写正式资产，评审通过并采纳后才一次性物化。
            </p>
          </div>

          <div class="panel panel-pad">
            <h3 class="section-title">
              运行历史
              <el-tag size="small" effect="plain">{{ runs.length }}</el-tag>
              <el-button
                link
                type="primary"
                class="req-runs__refresh"
                :loading="runsLoading"
                @click="loadRuns"
              >
                刷新
              </el-button>
            </h3>
            <el-select
              v-model="runFilter"
              clearable
              placeholder="全部状态"
              size="small"
              style="width: 100%; margin-bottom: 8px"
              @change="loadRuns"
            >
              <el-option
                v-for="opt in runStatusOptions"
                :key="opt.value"
                :label="opt.label"
                :value="opt.value"
              />
            </el-select>
            <div v-loading="runsLoading" class="req-run-list">
              <div
                v-for="run in runs"
                :key="run.id"
                class="req-run"
                :class="{ 'is-active': selectedRunId === run.id }"
                @click="selectRun(run)"
              >
                <div class="req-run__main">
                  <span class="req-run__title">{{ run.requirementTitle || run.title }}</span>
                  <span class="muted req-run__meta">{{ dateTimeText(run.createdAt) }}</span>
                </div>
                <el-tag size="small" :type="runStatusMeta(run.status).type">
                  {{ runStatusMeta(run.status).text }}
                </el-tag>
              </div>
              <span v-if="!runs.length && !runsLoading" class="muted req-run-empty">
                当前项目还没有流水线运行
              </span>
            </div>
          </div>
        </div>

        <div v-loading="detailLoading" class="panel panel-pad req-detail">
          <template v-if="selectedRun">
            <div class="req-detail__head">
              <div class="req-detail__heading">
                <h3 class="section-title">
                  {{ selectedRun.title }}
                  <el-tag size="small" :type="runStatusMeta(selectedRun.status).type">
                    {{ runStatusMeta(selectedRun.status).text }}
                  </el-tag>
                  <el-tag size="small" :type="reviewStatusMeta(selectedRun.reviewStatus).type" effect="plain">
                    {{ reviewStatusMeta(selectedRun.reviewStatus).text }}
                  </el-tag>
                </h3>
                <p class="muted req-detail__sub">
                  需求：{{ selectedRun.requirementTitle || '-' }} ｜ 创建：{{ dateTimeText(selectedRun.createdAt) }}
                </p>
              </div>
              <div class="req-detail__actions">
                <el-button
                  v-if="selectedRun.status === 'running'"
                  type="warning"
                  :icon="CircleClose"
                  :loading="actionLoading"
                  @click="cancelCurrent"
                >
                  取消运行
                </el-button>
                <template v-if="selectedRun.status === 'awaiting_review'">
                  <el-button
                    v-if="selectedRun.reviewStatus === 'pending'"
                    type="success"
                    :icon="Check"
                    :loading="actionLoading"
                    @click="reviewCurrent('approved')"
                  >
                    评审通过
                  </el-button>
                  <el-button
                    v-if="selectedRun.reviewStatus === 'pending'"
                    type="danger"
                    plain
                    :icon="CircleClose"
                    :loading="actionLoading"
                    @click="reviewCurrent('rejected')"
                  >
                    评审驳回
                  </el-button>
                  <el-button
                    v-if="selectedRun.reviewStatus === 'approved'"
                    type="primary"
                    :icon="Promotion"
                    :loading="actionLoading"
                    @click="adoptCurrent"
                  >
                    采纳为正式资产
                  </el-button>
                </template>
              </div>
            </div>

            <el-alert
              v-if="selectedRun.status === 'failed'"
              type="error"
              show-icon
              :closable="false"
              class="req-block"
              :title="`运行失败：${selectedRun.errorMessage || '未返回原因'}`"
            />
            <el-alert
              v-if="selectedRun.reviewStatus === 'rejected'"
              type="warning"
              show-icon
              :closable="false"
              class="req-block"
              :title="`评审驳回：${selectedRun.review?.comment || '未填写意见'}`"
            />

            <div class="req-steps">
              <div v-for="(step, idx) in selectedRun.steps" :key="step.order" class="req-step">
                <el-tag size="small" type="info">{{ idx + 1 }}</el-tag>
                <span class="req-step__name">{{ step.stepName }}</span>
                <span class="muted req-step__cap">{{ capabilityLabel(step.capability) }}</span>
              </div>
            </div>

            <div v-if="gateAudit" class="req-block">
              <div class="req-block__head">
                <span class="req-block__title">覆盖审计</span>
                <el-tag size="small" :type="gateAudit.passed ? 'success' : 'danger'">
                  {{ gateAudit.passed ? '门禁通过' : '门禁不通过' }}
                </el-tag>
                <el-tag size="small" effect="plain">
                  {{ gateAudit.mode === 'block' ? '阻断模式' : '告警模式' }}
                </el-tag>
              </div>
              <ul v-if="gateAudit.critical.length" class="req-issues req-issues--danger">
                <li v-for="(msg, i) in gateAudit.critical" :key="`c-${i}`">{{ msg }}</li>
              </ul>
              <ul v-if="gateAudit.warnings.length" class="req-issues req-issues--warning">
                <li v-for="(msg, i) in gateAudit.warnings" :key="`w-${i}`">{{ msg }}</li>
              </ul>
              <div class="req-metrics">
                <div class="req-metric">
                  <span class="muted">叶子覆盖率</span>
                  <strong>{{ percentText(gateAudit.metrics.leafCoverage * 100) }}</strong>
                  <em>{{ gateAudit.metrics.coveredLeaves }}/{{ gateAudit.metrics.totalLeaves }}</em>
                </div>
                <div class="req-metric">
                  <span class="muted">需求覆盖率</span>
                  <strong>{{ percentText(gateAudit.metrics.requirementCoverage * 100) }}</strong>
                </div>
                <div class="req-metric">
                  <span class="muted">用例完整度</span>
                  <strong>{{ percentText(gateAudit.metrics.caseCompleteness * 100) }}</strong>
                  <em>{{ gateAudit.metrics.completeCases }}/{{ gateAudit.metrics.totalCases }}</em>
                </div>
                <div class="req-metric">
                  <span class="muted">重复率</span>
                  <strong>{{ percentText(gateAudit.metrics.duplicateRate * 100) }}</strong>
                </div>
                <div class="req-metric">
                  <span class="muted">P0 覆盖</span>
                  <strong>{{ percentText(gateAudit.metrics.requirementCoverage * 100) }}</strong>
                  <em>{{ gateAudit.metrics.p0Covered }}/{{ gateAudit.metrics.p0Leaves }}</em>
                </div>
                <div class="req-metric">
                  <span class="muted">优先级覆盖</span>
                  <strong>{{ percentText(gateAudit.metrics.priorityCoverage * 100) }}</strong>
                </div>
                <div class="req-metric">
                  <span class="muted">异常/边界</span>
                  <strong>{{ gateAudit.metrics.exceptionBoundaryCovered ? '已覆盖' : '缺失' }}</strong>
                </div>
              </div>
              <el-table
                :data="gateAudit.leafDetails"
                border
                size="small"
                class="req-leaf-table"
                max-height="260"
              >
                <el-table-column prop="path" label="测试点路径" min-width="220" show-overflow-tooltip />
                <el-table-column prop="priority" label="优先级" width="80" />
                <el-table-column label="覆盖" width="90">
                  <template #default="scope">
                    <el-tag size="small" :type="scope.row.covered ? 'success' : 'info'">
                      {{ scope.row.covered ? '已覆盖' : '未覆盖' }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="对应用例" min-width="160" show-overflow-tooltip>
                  <template #default="scope">{{ scope.row.matchedCase || '-' }}</template>
                </el-table-column>
              </el-table>
            </div>

            <div v-if="selectedRun.status === 'adopted'" class="req-block">
              <div class="req-block__head">
                <span class="req-block__title">采纳结论</span>
                <el-tag size="small" type="success">已采纳</el-tag>
              </div>
              <p class="muted req-adopted-text">
                新增功能点 {{ selectedRun.adopted.modulesCreated ?? 0 }} 个，正式用例
                {{ selectedRun.adopted.casesCreated ?? 0 }} 条；采纳时间
                {{ dateTimeText(selectedRun.adopted.adoptedAt) }}
              </p>
            </div>

            <el-collapse v-model="activeArtifacts" class="req-artifacts">
              <el-collapse-item title="六维需求评审" name="requirement_review">
                <MarkdownView v-if="reviewMarkdown" :source="reviewMarkdown" />
                <span v-else class="muted">暂无评审产物</span>
              </el-collapse-item>
              <el-collapse-item :title="`测试点树（${testpointLeafCount} 个叶子）`" name="testpoints">
                <el-tree
                  v-if="testpointTree.length"
                  :data="testpointTree"
                  :props="treeProps"
                  default-expand-all
                >
                  <template #default="{ data }">
                    <span class="req-tree-node">
                      <span>{{ data.name }}</span>
                      <el-tag v-if="data.priority" size="small" effect="plain" class="req-tree-node__tag">
                        {{ data.priority }}
                      </el-tag>
                    </span>
                  </template>
                </el-tree>
                <span v-else class="muted">暂无测试点产物</span>
              </el-collapse-item>
              <el-collapse-item :title="`用例草稿（${caseDrafts.length} 条，采纳前不写正式用例）`" name="case_drafts">
                <el-table v-if="caseDrafts.length" :data="caseDrafts" border size="small" max-height="360">
                  <el-table-column prop="title" label="用例标题" min-width="180" show-overflow-tooltip />
                  <el-table-column label="类型" width="96">
                    <template #default="scope">{{ caseTypeText(scope.row.caseType) }}</template>
                  </el-table-column>
                  <el-table-column prop="priority" label="优先级" width="80" />
                  <el-table-column
                    prop="preconditions"
                    label="前置条件"
                    min-width="140"
                    show-overflow-tooltip
                  >
                    <template #default="scope">{{ scope.row.preconditions || '-' }}</template>
                  </el-table-column>
                  <el-table-column label="步骤" width="70" align="center">
                    <template #default="scope">{{ scope.row.steps?.length ?? 0 }}</template>
                  </el-table-column>
                  <el-table-column
                    prop="expectedResult"
                    label="预期结果"
                    min-width="160"
                    show-overflow-tooltip
                  >
                    <template #default="scope">{{ scope.row.expectedResult || '-' }}</template>
                  </el-table-column>
                </el-table>
                <span v-else class="muted">暂无用例草稿</span>
              </el-collapse-item>
            </el-collapse>
          </template>
          <el-empty v-else description="选择左侧运行查看步骤、门禁与产物" :image-size="90" />
        </div>
      </div>
    </template>

    <el-dialog v-model="preflightVisible" title="预检生成步骤" width="620px">
      <el-form label-width="96px">
        <el-form-item label="需求描述">
          <el-input
            v-model="preflightText"
            type="textarea"
            :rows="4"
            :placeholder="textareaHint('描述要做的事，例如：支付回调重复推送导致金额翻倍')"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="preflightVisible = false">取消</el-button>
        <el-button type="primary" :loading="preflighting" @click="confirmPreflight">预检</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="saveVisible"
      :title="loadedEntry ? '更新编排' : '保存为编排'"
      width="560px"
    >
      <el-alert
        v-if="loadedEntry"
        type="info"
        show-icon
        :closable="false"
        class="save-entry-alert"
        :title="`保存会更新「${loadedEntry.name}」并保留它的版本号；要另存为新编排请先点「清空」。`"
      />
      <el-form label-width="76px">
        <el-form-item label="编码" required>
          <el-input
            v-model="entryForm.code"
            :disabled="Boolean(loadedEntry)"
            placeholder="例如 requirement-to-cases"
          />
        </el-form-item>
        <el-form-item label="名称" required>
          <el-input v-model="entryForm.name" placeholder="例如 需求评审 → 用例生成" />
        </el-form-item>
        <el-form-item label="说明">
          <el-input v-model="entryForm.description" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="步骤">
          <span class="muted">
            {{ steps.length }} 步：{{
              steps.map((step) => step.name || labelOf(step.capability)).join(' → ')
            }}
          </span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="saveVisible = false">取消</el-button>
        <el-button type="primary" :loading="savingEntry" @click="saveEntry">
          {{ loadedEntry ? '更新' : '保存' }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  Bottom,
  Check,
  CircleClose,
  Close,
  Delete,
  FolderAdd,
  FullScreen,
  MagicStick,
  Plus,
  Promotion,
  RefreshLeft,
  Setting,
  Top,
  View,
} from '@element-plus/icons-vue'
import ProjectSwitcher from '@/components/ProjectSwitcher.vue'
import MarkdownView from '@/components/MarkdownView.vue'
import { labApi, requirementApi, workbenchApi } from '@/api'
import { caseTypeText, dateTimeText, percentText } from '@/utils/format'
import { textareaHint } from '@/utils/inputHints'
import { buildPreflightVariables, CAPABILITY_FORMS, variableLabel } from './capabilityForms'
import { useAiGuardStore } from '@/stores/aiGuard'
import type {
  PipelineArtifact,
  PipelineCaseDraft,
  PipelineCoverageAudit,
  PipelineResult,
  PipelineRun,
  PreflightResult,
  Requirement,
  TestpointNode,
  WorkbenchEntry,
} from '@/api/types'
import { usePromptTemplates } from '@/composables/usePromptTemplates'
import { useAppStore } from '@/stores/app'
import { useLabStore } from '@/stores/lab'

interface StepForm {
  key: string
  capability: string
  name: string
  moduleId: number | null
  variables: Record<string, string>
}

const labStore = useLabStore()
const route = useRoute()
const router = useRouter()
const aiGuard = useAiGuardStore()
const appStore = useAppStore()
const { variablesOf, loadMany } = usePromptTemplates()

const mode = ref<'free' | 'requirement'>('free')

const steps = ref<StepForm[]>([])
const result = ref<PipelineResult | null>(null)
const runError = ref('')
const running = ref(false)
const stopping = ref(false)
const continueOnError = ref(false)
const preflight = ref<PreflightResult | null>(null)
const preflightVisible = ref(false)
const preflightText = ref('')
const preflighting = ref(false)
const checking = ref(false)
const stepsFullscreen = ref(false)

// ---------------- 需求→用例流水线（固定模板模式） ----------------

const caseTypeOptions = [
  { label: '功能测试', value: 'functional' },
  { label: '异常测试', value: 'exception' },
  { label: '边界测试', value: 'boundary' },
  { label: '接口测试', value: 'interface' },
  { label: '安全测试', value: 'security' },
  { label: 'UI 测试', value: 'ui' },
]

const requirementStatusOptions = [
  { value: 'draft', label: '草稿' },
  { value: 'reviewing', label: '评审中' },
  { value: 'approved', label: '已通过' },
  { value: 'implemented', label: '已实现' },
  { value: 'rejected', label: '已否决' },
]

const runStatusOptions = [
  { value: 'running', label: '执行中' },
  { value: 'awaiting_review', label: '待审核' },
  { value: 'adopted', label: '已采纳' },
  { value: 'failed', label: '失败' },
  { value: 'cancelled', label: '已取消' },
]

const requirementOptions = ref<Requirement[]>([])
const requirementsLoading = ref(false)
const selectedRequirementId = ref<number | null>(null)
const gateMode = ref<'warn' | 'block'>('warn')
const caseTypes = ref<string[]>(['functional', 'exception', 'boundary', 'interface', 'security', 'ui'])
const caseCount = ref(10)
const starting = ref(false)

const runs = ref<PipelineRun[]>([])
const runsLoading = ref(false)
const runFilter = ref('')
const selectedRunId = ref<number | null>(null)
const selectedRun = ref<PipelineRun | null>(null)
const detailLoading = ref(false)
const actionLoading = ref(false)
const activeArtifacts = ref<string[]>(['requirement_review', 'testpoints', 'case_drafts'])
const treeProps = { label: 'name', children: 'children' }

function requirementStatusText(status: string): string {
  return requirementStatusOptions.find((item) => item.value === status)?.label ?? status
}

function runStatusMeta(
  status: PipelineRun['status'],
): { text: string; type: 'success' | 'danger' | 'warning' | 'info' } {
  switch (status) {
    case 'running':
      return { text: '执行中', type: 'warning' }
    case 'awaiting_review':
      return { text: '待审核', type: 'warning' }
    case 'adopted':
      return { text: '已采纳', type: 'success' }
    case 'failed':
      return { text: '失败', type: 'danger' }
    default:
      return { text: '已取消', type: 'info' }
  }
}

function reviewStatusMeta(
  status: PipelineRun['reviewStatus'],
): { text: string; type: 'success' | 'danger' | 'info' } {
  if (status === 'approved') return { text: '评审通过', type: 'success' }
  if (status === 'rejected') return { text: '评审驳回', type: 'danger' }
  return { text: '待评审', type: 'info' }
}

function capabilityLabel(code: string): string {
  return labStore.capabilities.find((item) => item.code === code)?.label ?? code
}

async function loadRequirements(): Promise<void> {
  const pid = appStore.currentProjectId
  requirementOptions.value = []
  selectedRequirementId.value = null
  if (!pid) return
  requirementsLoading.value = true
  try {
    const page = await requirementApi.list({ projectId: pid, pageSize: 100 })
    requirementOptions.value = page.list ?? []
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载需求失败')
  } finally {
    requirementsLoading.value = false
  }
}

async function loadRuns(): Promise<void> {
  const pid = appStore.currentProjectId
  if (!pid) {
    runs.value = []
    return
  }
  runsLoading.value = true
  try {
    const data = await labApi.pipelineRuns(pid, {
      pageSize: 50,
      ...(runFilter.value ? { status: runFilter.value } : {}),
    })
    runs.value = data.list ?? []
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载运行历史失败')
  } finally {
    runsLoading.value = false
  }
}

async function ensureRequirementData(): Promise<void> {
  await Promise.all([loadRequirements(), loadRuns()])
}

async function selectRun(run: PipelineRun): Promise<void> {
  const pid = appStore.currentProjectId
  if (!pid) return
  selectedRunId.value = run.id
  detailLoading.value = true
  try {
    selectedRun.value = await labApi.pipelineRun(run.id, pid)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载运行详情失败')
  } finally {
    detailLoading.value = false
  }
}

async function startRequirementPipeline(): Promise<void> {
  const pid = appStore.currentProjectId
  if (!pid) {
    ElMessage.warning('请先选择项目')
    return
  }
  if (!selectedRequirementId.value) {
    ElMessage.warning('请选择需求')
    return
  }
  if (!caseTypes.value.length) {
    ElMessage.warning('至少选择一种用例类型')
    return
  }
  if (!(await aiGuard.ensureExternalConfirmed())) {
    return
  }
  starting.value = true
  try {
    const run = await labApi.startPipeline({
      projectId: pid,
      requirementId: selectedRequirementId.value,
      gateMode: gateMode.value,
      caseTypes: [...caseTypes.value],
      count: caseCount.value,
    })
    if (run.status === 'awaiting_review') {
      ElMessage.success('流水线执行完成，等待人工审核')
    } else if (run.status === 'failed') {
      ElMessage.error(`流水线未通过门禁：${run.errorMessage || '详见覆盖审计'}`)
    } else {
      ElMessage.info(`流水线状态：${runStatusMeta(run.status).text}`)
    }
    await loadRuns()
    selectedRunId.value = run.id
    selectedRun.value = run
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '启动流水线失败')
  } finally {
    starting.value = false
  }
}

async function reviewCurrent(decision: 'approved' | 'rejected'): Promise<void> {
  const run = selectedRun.value
  if (!run) return
  let comment = ''
  try {
    const result = await ElMessageBox.prompt(
      decision === 'approved'
        ? '确认评审通过？通过后可采纳为正式资产。'
        : '请填写驳回原因（可选）',
      decision === 'approved' ? '评审通过' : '评审驳回',
      {
        confirmButtonText: decision === 'approved' ? '通过' : '驳回',
        cancelButtonText: '取消',
        inputType: 'textarea',
        inputPlaceholder: '评审意见（可选）',
      },
    )
    comment = (result.value || '').trim()
  } catch {
    return
  }
  actionLoading.value = true
  try {
    selectedRun.value = await labApi.reviewPipelineRun(run.id, { decision, comment })
    await loadRuns()
    ElMessage.success(decision === 'approved' ? '已通过评审，可采纳' : '已驳回')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '评审失败')
  } finally {
    actionLoading.value = false
  }
}

async function adoptCurrent(): Promise<void> {
  const run = selectedRun.value
  if (!run) return
  try {
    await ElMessageBox.confirm(
      `采纳后测试点物化进功能点树、用例草稿转正式用例（草稿不会提前写入）。预计生成用例 ${caseDrafts.value.length} 条，是否继续？`,
      '采纳流水线产物',
      { type: 'warning', confirmButtonText: '采纳', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  actionLoading.value = true
  try {
    const updated = await labApi.adoptPipelineRun(run.id)
    selectedRun.value = updated
    await loadRuns()
    ElMessage.success(
      `已采纳：新增功能点 ${updated.adopted.modulesCreated ?? 0} 个、正式用例 ${updated.adopted.casesCreated ?? 0} 条`,
    )
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '采纳失败')
  } finally {
    actionLoading.value = false
  }
}

async function cancelCurrent(): Promise<void> {
  const run = selectedRun.value
  if (!run) return
  try {
    await ElMessageBox.confirm('确认取消当前流水线？当前步骤跑完后结束。', '取消流水线', {
      type: 'warning',
      confirmButtonText: '取消运行',
      cancelButtonText: '保留',
    })
  } catch {
    return
  }
  actionLoading.value = true
  try {
    selectedRun.value = await labApi.cancelPipelineRun(run.id)
    await loadRuns()
    ElMessage.warning('流水线已取消')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '取消失败')
  } finally {
    actionLoading.value = false
  }
}

const gateAudit = computed<PipelineCoverageAudit | null>(() => {
  const gate = selectedRun.value?.gate
  if (gate && typeof gate === 'object' && 'passed' in gate) {
    return gate as PipelineCoverageAudit
  }
  return null
})

function artifactPayload(type: PipelineArtifact['artifactType']): unknown {
  return selectedRun.value?.artifacts?.find((item) => item.artifactType === type)?.payload
}

const reviewMarkdown = computed(() => {
  const payload = artifactPayload('requirement_review') as { markdown?: string } | undefined
  return payload?.markdown ?? ''
})

const testpointTree = computed<TestpointNode[]>(() => {
  const payload = artifactPayload('testpoints') as TestpointNode | undefined
  return payload?.name ? [payload] : []
})

function countLeaves(nodes: TestpointNode[]): number {
  let total = 0
  const walk = (node: TestpointNode): void => {
    if (!node.children?.length) {
      total += 1
      return
    }
    node.children.forEach(walk)
  }
  nodes.forEach(walk)
  return total
}

const testpointLeafCount = computed(() => countLeaves(testpointTree.value))

const caseDrafts = computed<PipelineCaseDraft[]>(() => {
  const payload = artifactPayload('case_drafts')
  return Array.isArray(payload) ? (payload as PipelineCaseDraft[]) : []
})

watch(
  mode,
  (value) => {
    if (value === 'requirement' && !runs.value.length && !runsLoading.value) {
      void ensureRequirementData()
    }
  },
)

watch(
  () => appStore.currentProjectId,
  () => {
    if (mode.value !== 'requirement') return
    selectedRun.value = null
    selectedRunId.value = null
    void loadRequirements()
    void loadRuns()
  },
)

const entries = ref<WorkbenchEntry[]>([])
const entryKeyword = ref('')
const entryStatus = ref('')

const filteredEntries = computed(() => {
  const text = entryKeyword.value.trim().toLowerCase()
  return entries.value.filter((entry) => {
    if (entryStatus.value && entry.status !== entryStatus.value) return false
    if (!text) return true
    return `${entry.name} ${entry.code}`.toLowerCase().includes(text)
  })
})
const entriesLoading = ref(false)
const moduleSettingsModuleId = computed(() => {
  const failedStep = result.value?.steps.find((step) => step.status === 'failed')
  const message = failedStep?.errorMessage || result.value?.errorMessage || ''
  if (!/功能点.*(?:未启用|已停用).*能力/.test(message)) return null
  const stepModuleId = failedStep ? steps.value[failedStep.order - 1]?.moduleId : null
  const queryModuleId = Number(route.query.moduleId ?? 0)
  const moduleId = stepModuleId || (queryModuleId > 0 ? queryModuleId : labStore.currentModuleId)
  return moduleId || null
})
const loadedEntry = ref<WorkbenchEntry | null>(null)
const saveVisible = ref(false)
const savingEntry = ref(false)
const entryForm = reactive({ code: '', name: '', description: '' })

/** 每个能力的变量清单，能力 → { 必填, 可选 }。 */
const varMap = reactive<Record<string, { required: string[]; optional: string[] }>>({})

function requiredOf(step: StepForm): string[] {
  return varMap[step.capability]?.required ?? []
}

function optionalOf(step: StepForm): string[] {
  return varMap[step.capability]?.optional ?? []
}

function labelOf(capability: string): string {
  return labStore.capabilities.find((item) => item.code === capability)?.label ?? capability
}

/** 缺项里的变量名转中文标签，避免界面直接露出英文 key。 */
function missingLabels(capability: string, names: string[]): string {
  return names.map((name) => variableLabel(capability, name)).join('、')
}

/** 变量值转可编辑文本：对象/数组序列化为 JSON，避免输入框露出 [object Object]。 */
function toText(value: unknown): string {
  if (value == null) {
    return ''
  }
  if (typeof value === 'object') {
    return JSON.stringify(value, null, 2)
  }
  return String(value)
}

function promptCodeOf(capability: string): string {
  return labStore.capabilities.find((item) => item.code === capability)?.promptCode ?? ''
}

async function refreshVars(capability: string): Promise<void> {
  if (!capability || varMap[capability]) {
    return
  }
  const code = promptCodeOf(capability)
  if (!code) {
    varMap[capability] = { required: [], optional: [] }
    return
  }
  varMap[capability] = await variablesOf(code)
}

function addStep(capability = ''): void {
  steps.value.push({
    key: `step-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    capability,
    name: capability ? labelOf(capability) : '',
    moduleId: null,
    variables: {},
  })
  if (capability) {
    void refreshVars(capability).then(() => {
      const step = steps.value[steps.value.length - 1]
      syncVariables(step)
    })
  }
}

function removeStep(index: number): void {
  steps.value.splice(index, 1)
}

function move(index: number, delta: number): void {
  const target = index + delta
  if (target < 0 || target >= steps.value.length) {
    return
  }
  const list = steps.value
  const [item] = list.splice(index, 1)
  list.splice(target, 0, item)
}

/** 能力变了就换一套变量；保留同名变量里已填的内容。 */
function syncVariables(step: StepForm): void {
  const names = [...requiredOf(step), ...optionalOf(step)]
  const next: Record<string, string> = {}
  names.forEach((name) => {
    next[name] = step.variables[name] ?? ''
  })
  step.variables = next
}

async function onCapabilityChange(step: StepForm): Promise<void> {
  step.name = labelOf(step.capability)
  await refreshVars(step.capability)
  syncVariables(step)
}

function resetSteps(): void {
  steps.value = []
  result.value = null
  runError.value = ''
  preflight.value = null
  loadedEntry.value = null
}

function entryStatusText(status: string): string {
  if (status === 'published') return '已发布'
  if (status === 'archived') return '已归档'
  return '草稿'
}

async function loadEntries(): Promise<void> {
  entriesLoading.value = true
  try {
    const data = await workbenchApi.entries({ pageSize: 100 })
    entries.value = data.list ?? []
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载已保存编排失败')
  } finally {
    entriesLoading.value = false
  }
}

function openSaveEntry(): void {
  if (!steps.value.some((step) => step.capability)) {
    ElMessage.warning('至少要有一个已选能力的步骤')
    return
  }
  entryForm.code = loadedEntry.value?.code ?? ''
  entryForm.name =
    loadedEntry.value?.name ??
    steps.value
      .map((step) => step.name || labelOf(step.capability))
      .filter(Boolean)
      .join(' → ')
      .slice(0, 120)
  entryForm.description = loadedEntry.value?.description ?? ''
  saveVisible.value = true
}

async function saveEntry(): Promise<void> {
  const code = entryForm.code.trim()
  const name = entryForm.name.trim()
  if (!code || !name) {
    ElMessage.warning('编码和名称为必填')
    return
  }
  const usable = steps.value.filter((step) => step.capability)
  if (!usable.length) {
    ElMessage.warning('至少要有一个已选能力的步骤')
    return
  }
  const payload = {
    code,
    name,
    capability: usable[0].capability,
    description: entryForm.description,
    triggers: loadedEntry.value?.triggers ?? [],
    required: loadedEntry.value?.required ?? [],
    knowledge: loadedEntry.value?.knowledge ?? [],
    workflow: usable.map((step) => ({
      capability: step.capability,
      name: step.name || labelOf(step.capability),
      moduleId: step.moduleId,
      variables: Object.fromEntries(
        Object.entries(step.variables).filter(([, value]) => String(value ?? '').trim()),
      ),
    })),
  }
  savingEntry.value = true
  try {
    if (loadedEntry.value) {
      await workbenchApi.updateEntry(loadedEntry.value.id, payload)
      ElMessage.success('编排已更新')
    } else {
      await workbenchApi.createEntry(payload)
      ElMessage.success('编排已保存')
    }
    saveVisible.value = false
    await loadEntries()
    loadedEntry.value = entries.value.find((item) => item.code === code) ?? null
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    savingEntry.value = false
  }
}

function ensureVariables(step: StepForm): void {
  ;[...requiredOf(step), ...optionalOf(step)].forEach((name) => {
    if (!(name in step.variables)) {
      step.variables[name] = ''
    }
  })
}

async function loadEntry(entry: WorkbenchEntry): Promise<void> {
  if (entry.status === 'published') {
    ElMessage.warning('已发布的编排为终态，不能载入编辑；如需调整请新建编排')
    return
  }
  result.value = null
  runError.value = ''
  preflight.value = null
  steps.value = (entry.workflow ?? []).map((item) => ({
    key: `step-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    capability: item.capability,
    name: item.name || labelOf(item.capability),
    moduleId: item.moduleId ?? null,
    variables: Object.fromEntries(
      Object.entries(item.variables ?? {}).map(([name, value]) => [name, toText(value)]),
    ),
  }))
  await Promise.all(steps.value.map((step) => refreshVars(step.capability)))
  steps.value.forEach(ensureVariables)
  loadedEntry.value = entry
  ElMessage.success(`已载入「${entry.name}」，请先执行前预检`)
}

async function copyEntry(entry: WorkbenchEntry): Promise<void> {
  result.value = null
  runError.value = ''
  preflight.value = null
  steps.value = (entry.workflow ?? []).map((item) => ({
    key: `step-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    capability: item.capability,
    name: item.name || labelOf(item.capability),
    moduleId: item.moduleId ?? null,
    variables: Object.fromEntries(
      Object.entries(item.variables ?? {}).map(([name, value]) => [name, toText(value)]),
    ),
  }))
  await Promise.all(steps.value.map((step) => refreshVars(step.capability)))
  steps.value.forEach(ensureVariables)
  loadedEntry.value = null
  ElMessage.success(`已复制「${entry.name}」到编辑区，保存时会生成新编排`)
}

async function publishEntry(entry: WorkbenchEntry): Promise<void> {
  try {
    const updated = await workbenchApi.publishEntry(entry.id)
    ElMessage.success(`已发布 v${updated.version}`)
    await loadEntries()
    if (loadedEntry.value?.id === entry.id) {
      loadedEntry.value = entries.value.find((item) => item.id === entry.id) ?? updated
    }
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '发布失败')
  }
}

async function removeEntry(entry: WorkbenchEntry): Promise<void> {
  if (entry.status === 'published') {
    ElMessage.warning('已发布的编排为终态，不能删除')
    return
  }
  try {
    await ElMessageBox.confirm(
      `删除编排「${entry.name}」？已产生的执行记录不受影响。`,
      '删除编排',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await workbenchApi.removeEntry(entry.id)
    if (loadedEntry.value?.id === entry.id) {
      loadedEntry.value = null
    }
    ElMessage.success('已删除')
    await loadEntries()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '删除失败')
  }
}

async function confirmPreflight(): Promise<void> {
  const text = preflightText.value.trim()
  if (!text) {
    ElMessage.warning('请先描述要做的事')
    return
  }
  preflighting.value = true
  try {
    const moduleQuery = Number(route.query.moduleId ?? 0)
    const data = await labApi.preflight({
      text,
      moduleId: moduleQuery > 0 ? moduleQuery : null,
      projectId: appStore.currentProjectId ?? undefined,
      topK: 3,
    })
    preflight.value = data
    preflightVisible.value = false
    // AI 实验室「执行前预检」里取消勾选的步骤不再进入本次执行
    const wanted = String(route.query.capabilities ?? '')
      .split(',')
      .map((item) => item.trim())
      .filter(Boolean)
    if (wanted.length) {
      const keep = new Set(wanted)
      data.tasks = data.tasks.filter((task) => keep.has(task.capability))
      data.order = data.order.filter((code) => keep.has(code))
      if (!data.tasks.length) {
        ElMessage.warning('所选步骤不在当前计划中，请回到能力总览重新勾选')
        return
      }
    }
    if (!data.tasks.length) {
      ElMessage.warning('没有匹配到候选能力')
      return
    }
    steps.value = []
    const projectName = appStore.currentProject?.name ?? ''
    for (const task of data.tasks) {
      addStep(task.capability)
    }
    await Promise.all(steps.value.map((step) => refreshVars(step.capability)))
    steps.value.forEach((step) => {
      const task = data.tasks.find((item) => item.capability === step.capability)
      step.name = task?.label ?? step.name
      step.moduleId = moduleQuery > 0 ? moduleQuery : null
      syncVariables(step)
      ;(CAPABILITY_FORMS[step.capability] ?? []).forEach((field) => {
        if (field.defaultValue != null && !step.variables[field.name]) {
          step.variables[field.name] = field.defaultValue
        }
      })
      const taskVariables = buildPreflightVariables([step.capability], text, projectName)
      Object.entries(taskVariables).forEach(([name, value]) => {
        if (!String(step.variables[name] ?? '').trim()) step.variables[name] = value
      })
      const missing = task?.missing ?? []
      missing.forEach((name) => {
        if (!step.variables[name]) step.variables[name] = ''
      })
    })
    const variables: Record<string, string> = {}
    steps.value.forEach((step) => {
      Object.entries(step.variables).forEach(([name, value]) => {
        if (String(value ?? '').trim()) variables[name] = String(value)
      })
    })
    preflight.value = await labApi.preflight({
      capabilities: data.order,
      variables,
      moduleId: moduleQuery > 0 ? moduleQuery : null,
      projectId: appStore.currentProjectId ?? undefined,
    })
    ElMessage.success(`预检完成：主任务 ${data.primary || '无'}，完整度 ${percentText(preflight.value.overallCompleteness * 100)}`)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '预检失败')
  } finally {
    preflighting.value = false
  }
}

async function generateFromPreflight(): Promise<void> {
  preflightText.value = preflightText.value || ''
  preflightVisible.value = true
}

/** 按当前步骤重新体检：各步变量合并后交回后端算一次，缺项与完整度立刻更新。 */
async function recheck(): Promise<void> {
  const capabilities = steps.value.map((step) => step.capability).filter(Boolean)
  if (!capabilities.length) {
    ElMessage.warning('还没有步骤')
    return
  }
  const variables: Record<string, string> = {}
  steps.value.forEach((step) => {
    Object.entries(step.variables).forEach(([name, value]) => {
      if (String(value ?? '').trim()) {
        variables[name] = String(value)
      }
    })
  })
  checking.value = true
  try {
    preflight.value = await labApi.preflight({
      capabilities,
      variables,
      projectId: appStore.currentProjectId ?? undefined,
    })
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '预检失败')
  } finally {
    checking.value = false
  }
}

function statusText(status: string): string {
  if (status === 'success') return '成功'
  if (status === 'failed') return '失败'
  if (status === 'skipped') return '跳过'
  if (status === 'running') return '执行中'
  if (status === 'cancelled') return '已取消'
  return '待执行'
}

function statusTagType(status: string): 'success' | 'danger' | 'info' | 'warning' {
  if (status === 'success') return 'success'
  if (status === 'failed') return 'danger'
  if (status === 'running') return 'warning'
  return 'info'
}

async function stop(): Promise<void> {
  stopping.value = true
  try {
    const outcome = await labApi.compositeCancel()
    if (outcome.cancelled) {
      ElMessage.warning('已请求停止，当前步骤跑完后结束')
    } else {
      ElMessage.info('当前没有正在执行的流水线')
    }
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '停止失败')
  } finally {
    stopping.value = false
  }
}

async function run(): Promise<void> {
  if (!steps.value.length) {
    ElMessage.warning('至少要有一个步骤')
    return
  }
  const missing: string[] = []
  steps.value.forEach((step, index) => {
    requiredOf(step).forEach((name) => {
      if (!String(step.variables[name] ?? '').trim()) {
        missing.push(
          `第 ${index + 1} 步「${step.name || labelOf(step.capability)}」缺 ${variableLabel(step.capability, name)}`,
        )
      }
    })
  })
  if (missing.length) {
    ElMessage.warning(missing.slice(0, 3).join('；'))
    return
  }
  if (!(await aiGuard.ensureExternalConfirmed())) {
    return
  }
  // 每次执行都只展示本次轨迹；请求失败时由 runError 就地说明并提供重试。
  result.value = null
  runError.value = ''
  running.value = true
  try {
    const payload = steps.value.map((step) => ({
      capability: step.capability,
      name: step.name || labelOf(step.capability),
      moduleId: step.moduleId,
      variables: Object.fromEntries(
        Object.entries(step.variables).filter(([, value]) => String(value ?? '').trim()),
      ),
    }))
    result.value = await labApi.compositeRun({
      steps: payload,
      title: steps.value.map((step) => step.name || labelOf(step.capability)).join(' → '),
      moduleId: labStore.currentModuleId,
      continueOnError: continueOnError.value,
    })
    const status = result.value?.status
    if (status === 'success') {
      ElMessage.success('流水线执行完成')
    } else if (status === 'cancelled') {
      ElMessage.warning('流水线已取消')
    } else {
      const failedStep = result.value?.steps.find((step) => step.status === 'failed')
      ElMessage.error(
        failedStep
          ? `第 ${failedStep.order} 步「${failedStep.stepName || failedStep.label}」失败：${failedStep.errorMessage || '未返回原因'}`
          : `流水线执行失败：${result.value?.errorMessage || '存在失败步骤'}`,
      )
    }
  } catch (err) {
    runError.value = runErrorText(err)
    ElMessage.error(runError.value)
  } finally {
    running.value = false
  }
}

/** 后端校验失败会回传缺哪几个变量；按中文标签重写提示，不把英文 key 和 steps[1] 抛给用户。 */
function runErrorText(err: unknown): string {
  const data = (err as { data?: unknown })?.data as
    | { missing?: string[]; index?: number; capability?: string }
    | undefined
  if (data?.missing?.length && data.capability) {
    return `第 ${data.index ?? 1} 步「${labelOf(data.capability)}」缺 ${missingLabels(data.capability, data.missing)}`
  }
  return err instanceof Error ? err.message : '执行失败'
}

function openModuleSettings(): void {
  if (!moduleSettingsModuleId.value) return
  void router.push({
    path: '/settings/modules',
    query: {
      moduleId: String(moduleSettingsModuleId.value),
      ...(appStore.currentProjectId ? { projectId: String(appStore.currentProjectId) } : {}),
    },
  })
}

function copyOutput(): void {
  const text = result.value?.output ?? ''
  if (!text) {
    ElMessage.warning('暂无产出')
    return
  }
  void navigator.clipboard.writeText(text).then(
    () => ElMessage.success('已复制到剪贴板'),
    () => ElMessage.error('复制失败，请手动选择文本'),
  )
}

function openStepResult(step: PipelineResult['steps'][number]): void {
  if (!step.recordId) return
  void router.push({ path: `/lab/${step.capability}`, query: { recordId: String(step.recordId) } })
}

onMounted(async () => {
  await appStore.ensureProjects()
  await labStore.loadCapabilities()
  await labStore.loadModuleOptions(appStore.currentProjectId ?? undefined)
  const codes = labStore.capabilities
    .map((item) => item.promptCode)
    .filter((code): code is string => Boolean(code))
  await loadMany(codes)
  codes.forEach((code) => {
    void variablesOf(code).then((vars) => {
      const owner = labStore.capabilities.find((item) => item.promptCode === code)
      if (owner) {
        varMap[owner.code] = vars
      }
    })
  })
  await loadEntries()
  preflightText.value = String(route.query.text ?? '')
  if (route.query.auto === '1' && preflightText.value.trim()) {
    await confirmPreflight()
  }
})
</script>

<style scoped>
.pipeline-alert {
  margin-bottom: 12px;
}

.pipeline-task-brief {
  margin-bottom: 12px;
}

.pipeline-layout {
  display: grid;
  grid-template-columns: minmax(380px, 520px) 1fr;
  gap: 12px;
  align-items: start;
}

.pipeline-left {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}

.saved-panel__filters {
  margin: 8px 0;
}

.saved-panel__refresh {
  margin-left: auto;
}

.saved-entry-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 220px;
  overflow-y: auto;
}

.saved-entry {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 7px 9px;
  border: 1px solid var(--aitp-border);
  border-radius: 6px;
}

.saved-entry.is-active {
  border-color: var(--el-color-primary);
  background: var(--aitp-hover);
}

.saved-entry__main {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.saved-entry__name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
  font-weight: 600;
}

.saved-entry__meta {
  font-size: 12px;
}

.saved-entry__actions {
  display: flex;
  flex-shrink: 0;
  gap: 2px;
}

.saved-panel__empty {
  font-size: 12px;
}

.saved-panel__hint {
  margin: 8px 0 0;
  font-size: 12px;
}

.save-entry-alert {
  margin-bottom: 12px;
}

.section-title {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0 0 12px;
  font-size: 15px;
}

.preflight-box {
  border: 1px solid var(--aitp-border);
  border-radius: 8px;
  padding: 10px 12px;
  margin-bottom: 12px;
  background: var(--aitp-hover);
}

.preflight-box__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
  font-weight: 600;
}

.preflight-box__actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.preflight-box__hint {
  margin: 0;
  font-size: 13px;
}

.preflight-box__list {
  margin: 8px 0 0;
  padding-left: 18px;
  line-height: 1.9;
  font-size: 13px;
}

.preflight-box__list strong {
  margin-right: 8px;
}

.missing {
  color: var(--el-color-danger);
  margin-left: 8px;
}

.step-card {
  border: 1px solid var(--aitp-border);
  border-radius: 8px;
  margin-bottom: 10px;
  background: var(--aitp-panel);
}

.step-card__head {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 10px;
  border-bottom: 1px solid var(--aitp-border);
}

.step-card__body {
  padding: 10px 12px 2px;
}

.add-step {
  width: 100%;
}

.steps-fullscreen-toggle {
  margin-left: auto;
}

/* 全屏编辑：把执行步骤面板提升为覆盖视口的编辑区，仍编辑同一份 steps 状态。 */
.steps-fullscreen {
  position: fixed;
  inset: 0;
  z-index: 2000;
  margin: 0;
  border-radius: 0;
  overflow-y: auto;
  background: var(--aitp-panel);
  padding: 20px 28px;
}

.steps-fullscreen .step-card__body :deep(textarea) {
  min-height: 120px;
}

.pipeline-run-error {
  margin-bottom: 12px;
}

.pipeline-run-error :deep(.el-alert__content) {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  flex-wrap: wrap;
}

.pipeline-run-error :deep(.el-alert__description) {
  margin-top: 4px;
}

.pipeline-output {
  margin-top: 14px;
}

.pipeline-module-settings {
  margin-top: 10px;
}

.pipeline-output__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}

.output-pre {
  background: var(--aitp-subtle);
  border: 1px solid var(--aitp-border);
  border-radius: 6px;
  padding: 12px;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: 'Cascadia Mono', Consolas, monospace;
  font-size: 12px;
  margin: 0 0 10px;
  max-height: 420px;
  overflow-y: auto;
}

/* 需求→用例流水线（固定模板模式） */
.req-layout {
  display: grid;
  grid-template-columns: minmax(340px, 420px) 1fr;
  gap: 12px;
  align-items: start;
}

.req-left {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}

.req-tip {
  margin: 4px 0 0;
  font-size: 12px;
  line-height: 1.7;
}

.req-option__label {
  margin-right: 8px;
}

.req-option__tag {
  float: right;
}

.req-runs__refresh {
  margin-left: auto;
}

.req-run-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 360px;
  overflow-y: auto;
}

.req-run {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 10px;
  border: 1px solid var(--aitp-border);
  border-radius: 6px;
  cursor: pointer;
}

.req-run.is-active {
  border-color: var(--el-color-primary);
  background: var(--aitp-hover);
}

.req-run__main {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.req-run__title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
  font-weight: 600;
}

.req-run__meta {
  font-size: 12px;
}

.req-run-empty {
  font-size: 12px;
}

.req-detail {
  min-height: 420px;
}

.req-detail__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}

.req-detail__heading {
  min-width: 0;
}

.req-detail__sub {
  margin: 0;
  font-size: 12px;
}

.req-detail__actions {
  display: flex;
  flex-shrink: 0;
  gap: 8px;
}

.req-block {
  border: 1px solid var(--aitp-border);
  border-radius: 8px;
  padding: 10px 12px;
  margin-bottom: 12px;
  background: var(--aitp-panel);
}

.req-block__head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
  font-weight: 600;
}

.req-block__title {
  font-size: 14px;
}

.req-issues {
  margin: 0 0 8px;
  padding-left: 18px;
  font-size: 13px;
  line-height: 1.8;
}

.req-issues--danger li {
  color: var(--el-color-danger);
}

.req-issues--warning li {
  color: var(--el-color-warning);
}

.req-steps {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 12px;
}

.req-step {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
}

.req-step__name {
  font-weight: 600;
}

.req-step__cap {
  font-size: 12px;
}

.req-metrics {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(130px, 1fr));
  gap: 8px;
  margin-bottom: 10px;
}

.req-metric {
  display: flex;
  flex-direction: column;
  gap: 2px;
  border: 1px solid var(--aitp-border);
  border-radius: 6px;
  padding: 8px;
  background: var(--aitp-subtle);
}

.req-metric strong {
  font-size: 15px;
}

.req-metric em {
  font-style: normal;
  font-size: 12px;
}

.req-leaf-table {
  margin-top: 8px;
}

.req-adopted-text {
  margin: 0;
  font-size: 13px;
}

.req-artifacts {
  margin-top: 4px;
}

.req-tree-node {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.req-tree-node__tag {
  transform: scale(0.9);
}
</style>
