<template>
  <div class="page">
    <div class="page-header">
      <h2 class="page-title">AI 流水线</h2>
      <div class="toolbar" style="margin: 0">
        <ProjectSwitcher />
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
          <el-tooltip
            content="接力执行：下一步自动接上一步产出（只填白名单字段，手填值优先）"
            placement="bottom"
          >
            <el-switch
              v-model="chainExecution"
              active-text="接力执行"
              inactive-text="不接力"
              inline-prompt
              style="margin: 0 8px"
            />
          </el-tooltip>
          <el-button type="primary" :icon="Promotion" :loading="running" @click="run">
            顺序执行
          </el-button>
          <el-button v-if="running" type="warning" :icon="CircleClose" :loading="stopping" @click="stop">
            停止
          </el-button>
        </template>
      </div>
    </div>

    <el-tabs v-model="modeTab" class="ia-page-tabs pipeline-mode-tabs">
      <el-tab-pane label="需求→用例" name="requirement" />
      <el-tab-pane label="自由编排" name="free" />
    </el-tabs>

    <template v-if="mode === 'free'">
    <el-alert
      type="info"
      show-icon
      :closable="false"
      class="pipeline-alert"
      title="多个入口按顺序跑成一个流水线：父任务串起子任务，每步都留轨迹，失败可选择继续或中断。"
    />

    <el-alert
      v-if="!appStore.currentProjectId"
      type="warning"
      show-icon
      :closable="false"
      class="pipeline-alert"
      title="还没有选择项目"
      description="顺序执行的产物不会归入任何项目：按项目过滤的待审池、历史产出和统计都看不到。建议先在顶栏选择项目再执行。"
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
                <div class="saved-entry__title">
                  <el-tag size="small" :type="entryStatusMeta(entry.status).type" effect="plain">
                    {{ entryStatusMeta(entry.status).text }}
                  </el-tag>
                  <span class="saved-entry__name">{{ entry.name }}</span>
                </div>
                <span class="muted saved-entry__meta">
                  {{ entry.workflow?.length ?? 0 }} 步 · v{{ entry.version }}
                </span>
              </div>
              <div class="saved-entry__actions">
                <el-button link type="primary" :disabled="entry.status !== 'draft'" @click="loadEntry(entry)">载入</el-button>
                <el-button v-if="entry.status === 'draft'" link @click="publishEntry(entry)">发布</el-button>
                <el-button link type="primary" @click="copyEntry(entry)">复制</el-button>
                <el-button v-if="entry.status !== 'archived'" link @click="archiveEntry(entry)">归档</el-button>
                <el-button link type="danger" :disabled="entry.status === 'published'" @click="removeEntry(entry)">删除</el-button>
              </div>
            </div>
            <span v-if="!filteredEntries.length && !entriesLoading" class="muted saved-panel__empty">
              还没有保存的编排；配好步骤后点「保存为编排」
            </span>
          </div>
          <p class="muted saved-panel__hint">
            草稿可载入继续改参数再执行；发布即终态，锁定编辑与删除，如需调整请新建编排；
            不再使用的草稿或已发布编排可归档，归档后锁定编辑，可在状态筛选「已归档」中找回。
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
                <el-form-item
                  v-for="item in stepFields(step)"
                  :key="item.field.name"
                  :label="item.field.label"
                  :required="item.required"
                >
                  <el-select
                    v-if="item.field.type === 'select'"
                    v-model="step.variables[item.field.name]"
                    class="step-field"
                    filterable
                    allow-create
                    default-first-option
                    clearable
                    :placeholder="fieldPlaceholder(item)"
                  >
                    <el-option
                      v-for="option in visibleOptions(item.field, stepContext(step))"
                      :key="option.value"
                      :label="option.label"
                      :value="option.value"
                    />
                  </el-select>
                  <el-select
                    v-else-if="item.field.type === 'multiselect'"
                    :model-value="splitList(step.variables[item.field.name])"
                    class="step-field"
                    multiple
                    filterable
                    allow-create
                    default-first-option
                    collapse-tags
                    collapse-tags-tooltip
                    :placeholder="fieldPlaceholder(item)"
                    @update:model-value="setMultiValue(step, item.field.name, $event)"
                  >
                    <el-option
                      v-for="option in visibleOptions(item.field, stepContext(step))"
                      :key="option.value"
                      :label="option.label"
                      :value="option.value"
                    />
                  </el-select>
                  <el-autocomplete
                    v-else-if="item.field.type === 'project'"
                    v-model="step.variables[item.field.name]"
                    class="step-field"
                    :fetch-suggestions="projectSuggestions"
                    :trigger-on-focus="true"
                    clearable
                    :placeholder="fieldPlaceholder(item)"
                  />
                  <el-input
                    v-else-if="item.field.type === 'number'"
                    v-model="step.variables[item.field.name]"
                    type="number"
                    :placeholder="fieldPlaceholder(item)"
                  />
                  <el-input
                    v-else-if="item.field.type === 'textarea'"
                    v-model="step.variables[item.field.name]"
                    type="textarea"
                    :rows="stepsFullscreen ? 6 : 3"
                    :placeholder="textareaHint(fieldPlaceholder(item))"
                  />
                  <el-input
                    v-else
                    v-model="step.variables[item.field.name]"
                    :placeholder="fieldPlaceholder(item)"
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
          <el-tooltip
            v-if="result && retryableSteps.length"
            content="已成功的步骤沿用上次产出（不重新调用模型、不重复计费），只重跑失败和跳过的步骤"
            placement="top"
          >
            <el-button
              plain
              type="primary"
              size="small"
              :disabled="running"
              @click="run({ retryOf: result.parentTaskId })"
            >
              只重跑失败步（{{ retryableSteps.length }}）
            </el-button>
          </el-tooltip>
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

        <div v-if="running" class="pipeline-run-progress">
          <el-progress :percentage="runProgress" :stroke-width="10" :status="runProgress >= 100 ? 'success' : ''" />
          <span class="muted">
            {{ runTaskId ? `任务 #${runTaskId} 执行中，已完成 ${runProgress}%（按步骤推进）` : '正在提交执行任务…' }}
          </span>
        </div>

        <el-table v-if="result" :data="result.steps" border size="small">
          <el-table-column prop="order" label="#" width="52" align="center" />
          <el-table-column label="步骤" min-width="150">
            <template #default="scope">
              <span>{{ scope.row.stepName }}</span>
              <el-tag v-if="scope.row.reused" size="small" type="info" effect="plain">沿用上次</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="label" label="能力" width="130" />
          <el-table-column label="状态" width="90">
            <template #default="scope">
              <el-tag size="small" :type="statusTagType(scope.row.status)">
                {{ statusText(scope.row.status) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="model" label="模型" width="160">
            <template #default="scope">
              <span class="muted">{{ scope.row.modelLabel || scope.row.model || '-' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="耗时" width="86" align="right">
            <template #default="scope">
              {{ scope.row.reused ? '沿用' : (scope.row.latencyMs ?? '-') }}
            </template>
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
                  <template #header>
                    <div class="req-select__header">
                      <span class="muted">当前项目共 {{ requirementOptions.length }} 条需求</span>
                      <el-button
                        link
                        type="primary"
                        :icon="Refresh"
                        :loading="requirementsLoading"
                        @click="refreshRequirementScope"
                      >
                        刷新
                      </el-button>
                    </div>
                  </template>
                </el-select>
              </el-form-item>
              <el-form-item label="目标版本">
                <el-select
                  v-model="selectedVersionId"
                  clearable
                  filterable
                  placeholder="默认跟随需求版本，留空＝未分配版本"
                  style="width: 100%"
                >
                  <el-option
                    v-for="opt in versionOptions"
                    :key="opt.value"
                    :label="opt.label"
                    :value="opt.value"
                  />
                </el-select>
              </el-form-item>
              <el-form-item v-if="selectedRequirementId" label="需求附件">
                <el-alert
                  v-if="attachmentCounts.files + attachmentCounts.images > 0"
                  type="info"
                  show-icon
                  :closable="false"
                  :title="`该需求含 ${attachmentCounts.files} 个文件附件、${attachmentCounts.images} 个图片附件，发起后将一并纳入解析`"
                />
                <span v-else class="muted">该需求暂无附件</span>
              </el-form-item>
              <el-form-item label="覆盖门禁">
                <el-radio-group v-model="gateMode">
                  <el-radio-button value="warn">仅告警</el-radio-button>
                  <el-radio-button value="block">不过即失败</el-radio-button>
                </el-radio-group>
              </el-form-item>
              <el-form-item label="去重口径">
                <el-select v-model="dedupMode" style="width: 100%">
                  <el-option label="跟随功能点配置（默认）" :value="''" />
                  <el-option label="仅标记：疑似重复只标注、不摘除" value="mark" />
                  <el-option label="增量去重：完全重复自动摘除" value="increment" />
                </el-select>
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
                <el-button
                  v-if="starting && pipelineTaskId"
                  type="danger"
                  plain
                  :loading="cancellingPipeline"
                  @click="cancelPipelineTask"
                >取消执行（任务 #{{ pipelineTaskId }}）</el-button>
              </el-form-item>
            </el-form>
            <p class="muted req-tip">
              覆盖审计与生成去重均为本地确定性计算，不烧模型额度；草稿阶段不写正式资产，评审通过并采纳后才一次性物化。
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
                  <span class="muted req-run__meta">
                    {{ dateTimeText(run.createdAt) }}<template v-if="run.versionCode"> ｜ {{ run.versionCode }}</template>
                  </span>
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
                  <el-tag
                    v-if="selectedRun.status === 'awaiting_review' && selectedRun.reviewStatus === 'pending'"
                    size="small"
                    :type="reviewStatusMeta(selectedRun.reviewStatus).type"
                    effect="plain"
                  >
                    {{ reviewStatusMeta(selectedRun.reviewStatus).text }}
                  </el-tag>
                  <el-tag v-if="(selectedRun.revisionRound ?? 1) > 1" size="small" type="info" effect="plain">
                    第 {{ selectedRun.revisionRound }} 轮
                  </el-tag>
                  <el-button v-if="selectedRun.parentRunId" text size="small" @click="jumpToParentRun">
                    上一轮 #{{ selectedRun.parentRunId }}
                  </el-button>
                </h3>
                <p class="muted req-detail__sub">
                  需求：{{ selectedRun.requirementTitle || '-' }}
                  ｜ 版本：{{ selectedRun.versionCode || '未分配' }}
                  ｜ 创建：{{ dateTimeText(selectedRun.createdAt) }}
                </p>
              </div>
              <div class="req-detail__actions">
                <el-button
                  v-if="canOpenReview"
                  type="primary"
                  :icon="View"
                  @click="reviewVisible = true"
                >
                  全屏审阅
                </el-button>
                <el-button
                  v-if="gateBlockedSelected"
                  type="warning"
                  :icon="MagicStick"
                  :loading="actionLoading"
                  @click="waiveGateQuick"
                >
                  门禁豁免
                </el-button>
                <el-button
                  v-if="selectedRun.status === 'running'"
                  type="warning"
                  :icon="CircleClose"
                  :loading="actionLoading"
                  @click="cancelCurrent"
                >
                  取消运行
                </el-button>
                <template v-if="selectedRun.status === 'awaiting_review' || selectedRun.status === 'approved'">
                  <el-button
                    v-if="selectedRun.status === 'awaiting_review' && selectedRun.reviewStatus === 'pending'"
                    type="success"
                    :icon="Check"
                    :loading="actionLoading"
                    @click="reviewCurrent('approved')"
                  >
                    评审通过
                  </el-button>
                  <el-button
                    v-if="selectedRun.status === 'awaiting_review' && selectedRun.reviewStatus === 'pending'"
                    type="danger"
                    plain
                    :icon="CircleClose"
                    :loading="actionLoading"
                    @click="reviewCurrent('rejected')"
                  >
                    评审驳回
                  </el-button>
                  <el-button
                    v-if="selectedRun.status === 'approved'
                      || (selectedRun.status === 'awaiting_review' && selectedRun.reviewStatus === 'approved')"
                    type="primary"
                    :icon="Promotion"
                    :loading="actionLoading"
                    @click="adoptCurrent"
                  >
                    采纳为正式资产（{{ draftSelection.length }}/{{ caseDrafts.length }} 条）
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
            <el-alert
              v-if="attachmentEvidence"
              type="success"
              plain
              show-icon
              :closable="false"
              class="req-block"
              :title="`需求附件已一并纳入解析：文件 ${attachmentEvidence.files.length} 个、图片 ${attachmentEvidence.images.length} 个`"
              :description="attachmentEvidence.notes.join('；')"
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

            <div v-if="dedupReport" class="req-block">
              <div class="req-block__head">
                <span class="req-block__title">生成去重</span>
                <el-tag size="small" type="info" effect="plain">本地确定性计算 · 不烧模型额度</el-tag>
              </div>
              <div class="req-dedup-grid">
                <div v-for="card in dedupCards" :key="card.key" class="req-dedup-card">
                  <div class="req-dedup-card__head">
                    <span>{{ card.title }}</span>
                    <el-tag size="small" effect="plain">
                      {{ card.conclusion.modeLabel || card.conclusion.mode }}
                    </el-tag>
                    <el-tag
                      v-if="card.conclusion.error"
                      size="small"
                      type="danger"
                      effect="plain"
                    >
                      判定失败
                    </el-tag>
                    <el-tag
                      v-else-if="Number(card.conclusion.hitCount ?? 0) > 0"
                      size="small"
                      type="warning"
                      effect="plain"
                    >
                      命中 {{ card.conclusion.hitCount }} 条
                    </el-tag>
                    <el-tag v-else size="small" type="success" effect="plain">未发现重复</el-tag>
                  </div>
                  <el-alert
                    v-if="card.conclusion.error"
                    type="error"
                    show-icon
                    :closable="false"
                    :title="card.conclusion.error"
                    class="req-dedup-card__alert"
                  />
                  <div class="req-dedup-card__metrics">
                    <span class="muted">比对 <strong>{{ card.conclusion.compared ?? 0 }}</strong> 条</span>
                    <span class="muted">基线 <strong>{{ card.conclusion.existingTotal ?? 0 }}</strong> 条</span>
                    <span class="muted">疑似 <strong>{{ card.conclusion.suspectCount ?? 0 }}</strong></span>
                    <span class="muted">摘除 <strong>{{ card.conclusion.droppedCount ?? 0 }}</strong></span>
                  </div>
                  <ul v-if="card.conclusion.notes?.length" class="req-dedup-card__notes">
                    <li v-for="(note, i) in card.conclusion.notes" :key="`n-${i}`">{{ note }}</li>
                  </ul>
                  <el-table
                    v-if="card.conclusion.items?.length"
                    :data="card.conclusion.items"
                    border
                    size="small"
                    max-height="220"
                  >
                    <el-table-column prop="title" label="产出标题" min-width="160" show-overflow-tooltip />
                    <el-table-column label="撞上" min-width="140" show-overflow-tooltip>
                      <template #default="scope">
                        {{ scope.row.matchedTitle || scope.row.matchedRef || '-' }}
                      </template>
                    </el-table-column>
                    <el-table-column label="相似度" width="84" align="center">
                      <template #default="scope">{{ similarityPercent(scope.row.similarity) }}</template>
                    </el-table-column>
                    <el-table-column label="来源" width="76" align="center">
                      <template #default="scope">{{ dedupSourceText(scope.row.source) }}</template>
                    </el-table-column>
                    <el-table-column label="状态" width="88" align="center">
                      <template #default="scope">
                        <el-tag
                          size="small"
                          :type="scope.row.dropped ? 'danger' : 'warning'"
                          effect="plain"
                        >
                          {{ scope.row.dropped ? '已摘除' : '疑似重复' }}
                        </el-tag>
                      </template>
                    </el-table-column>
                  </el-table>
                </div>
              </div>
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
              <el-collapse-item
                :title="`用例草稿（${caseDrafts.length} 条，采纳前不写正式用例）`"
                name="case_drafts"
              >
                <div v-if="canAdoptDrafts && draftSuspectRows.length" class="req-draft-dedup">
                  <span class="req-draft-dedup__text">
                    疑似重复 {{ draftSuspectRows.length }} 条已默认不勾选，确认不是重复可一键恢复；
                    当前勾选 {{ draftSelection.length }} 条。
                  </span>
                  <el-button
                    size="small"
                    :type="draftSuspectsRestored ? 'default' : 'warning'"
                    @click="toggleDraftSuspects"
                  >
                    {{ draftSuspectsRestored ? '取消勾选疑似重复' : `一键恢复 ${draftSuspectRows.length} 条` }}
                  </el-button>
                </div>
                <el-table
                  v-if="caseDraftRows.length"
                  ref="draftTable"
                  :data="caseDraftRows"
                  border
                  size="small"
                  max-height="360"
                  @selection-change="onDraftSelectionChange"
                >
                  <el-table-column v-if="canAdoptDrafts" type="selection" width="42" />
                  <el-table-column label="用例标题" min-width="180" show-overflow-tooltip>
                    <template #default="scope">
                      <span class="req-draft-title">
                        <span>{{ scope.row.title }}</span>
                        <el-tooltip
                          v-if="scope.row.dupSuspect"
                          :content="dedupHitTip(scope.row.dupSuspect)"
                          placement="top"
                        >
                          <el-tag size="small" type="warning" effect="plain">疑似重复</el-tag>
                        </el-tooltip>
                      </span>
                    </template>
                  </el-table-column>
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

    <PipelineReviewWorkbench
      v-model="reviewVisible"
      :run-id="selectedRunId"
      :run="selectedRun"
      @updated="onWorkbenchUpdated"
      @rerun="onWorkbenchRerun"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onActivated, onMounted, reactive, ref, watch } from 'vue'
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
  Refresh,
  RefreshLeft,
  Setting,
  Top,
  View,
} from '@element-plus/icons-vue'
import ProjectSwitcher from '@/components/ProjectSwitcher.vue'
import MarkdownView from '@/components/MarkdownView.vue'
import PipelineReviewWorkbench from './PipelineReviewWorkbench.vue'
import { attachmentApi, labApi, requirementApi, taskApi, workbenchApi } from '@/api'
import { useBadgeStore } from '@/stores/badges'
import { useProjectVersionOptions } from '@/composables/useProjectOptions'
import { caseTypeText, dateTimeText, percentText } from '@/utils/format'
import { textareaHint } from '@/utils/inputHints'
import {
  buildPreflightVariables,
  CAPABILITY_FORMS,
  optionPromptText,
  variableLabel,
  visibleOptions,
} from './capabilityForms'
import type { CapabilityField } from './capabilityForms'
import { useAiGuardStore } from '@/stores/aiGuard'
import type {
  BusinessAttachment,
  LabDedupConclusion,
  LabDedupHit,
  PipelineArtifact,
  PipelineCaseDraft,
  PipelineCoverageAudit,
  PipelineDedupReport,
  PipelineResult,
  PipelineRun,
  PreflightResult,
  Requirement,
  TestpointNode,
  WorkbenchEntry,
} from '@/api/types'
import { usePromptTemplates } from '@/composables/usePromptTemplates'
import { readRequirementDraftMeta, resolveRequirementText } from '@/utils/requirementDraft'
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
const badgeStore = useBadgeStore()
const aiGuard = useAiGuardStore()
const appStore = useAppStore()
const { variablesOf, loadMany } = usePromptTemplates()

function initialMode(): 'free' | 'requirement' {
  const requested = String(route.query.mode ?? '')
  if (requested === 'free' || requested === 'requirement') return requested
  const hasTask =
    route.query.auto === '1' ||
    String(route.query.textToken ?? '').trim() !== '' ||
    String(route.query.text ?? '').trim() !== '' ||
    String(route.query.capabilities ?? '').trim() !== ''
  return hasTask ? 'free' : 'requirement'
}

const mode = ref<'free' | 'requirement'>(initialMode())

/**
 * 「按计划执行」带过来的能力路由出处（含「模型判断 / 关键词兜底」）。
 * 只跟着本次深链的短 token 走：手动加出来的步骤不会被安上不存在的出处。
 */
const routeTrace = computed(() => {
  const meta = readRequirementDraftMeta(String(route.query.textToken ?? ''))
  return (meta.routes ?? []).map((item) => ({
    capability: item.capability,
    score: item.score,
    reason: item.reason,
    source: item.source,
  }))
})

/** URL 是深链的唯一事实来源：需求页「查看运行」会带 mode=requirement。 */
function syncModeFromQuery(): void {
  const requested = String(route.query.mode ?? '')
  if (requested === 'free' || requested === 'requirement') {
    mode.value = requested
    return
  }
  // 兼容旧链接：带 requirementId/runId 的链接也应落在需求模式
  if (route.query.requirementId || route.query.runId) {
    mode.value = 'requirement'
  }
}

const modeTab = computed({
  get: () => mode.value,
  set: (value: string | number) => {
    if (value !== 'free' && value !== 'requirement') return
    mode.value = value
    // 手动选择要写回 URL，否则 keep-alive 再次激活时会被旧深链的 mode 拉回去。
    if (route.query.mode !== value) {
      void router.replace({
        path: route.path,
        query: { ...route.query, mode: value },
      })
    }
  },
})

const steps = ref<StepForm[]>([])
const result = ref<PipelineResult | null>(null)
const runError = ref('')
const running = ref(false)
const stopping = ref(false)
const continueOnError = ref(false)
/** 接力执行：第二步起用上一步产出填白名单变量（手填优先）；默认开，符合「一条链跑到底」的用法 */
const chainExecution = ref(true)
/** 本次顺序执行的后台任务号与进度：有任务号才能按任务取消、按步数看进度 */
const runTaskId = ref<number | null>(null)
const runProgress = ref(0)
/** 本次轨迹里失败/跳过的步骤：有它们才给「只重跑失败步」入口 */
const retryableSteps = computed(() =>
  (result.value?.steps ?? []).filter((step) => step.status === 'failed' || step.status === 'skipped'),
)
/** 上一次执行里已成功的步骤序号：只重跑失败步时这些步骤不重跑、也不再校验必填 */
function reusedOrders(previous: PipelineResult | null): Set<number> {
  return new Set(
    (previous?.steps ?? [])
      .filter((step) => step.status === 'success')
      .map((step) => step.order),
  )
}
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
  { value: 'approved', label: '评审通过' },
  { value: 'rejected', label: '评审驳回' },
  { value: 'adopted', label: '已采纳' },
  { value: 'failed', label: '失败' },
  { value: 'cancelled', label: '已取消' },
]

const requirementOptions = ref<Requirement[]>([])
const requirementsLoading = ref(false)
const selectedRequirementId = ref<number | null>(null)
const { versionOptions, loadVersionOptions } = useProjectVersionOptions()
const selectedVersionId = ref<number | null>(null)
const requirementAttachments = ref<BusinessAttachment[]>([])
const gateMode = ref<'warn' | 'block'>('warn')
// 空串＝跟随功能点配置；mark/increment 显式覆盖本次运行的去重口径
const dedupMode = ref<'' | 'mark' | 'increment'>('')
const caseTypes = ref<string[]>(['functional', 'exception', 'boundary', 'interface', 'security', 'ui'])
const caseCount = ref(10)
const starting = ref(false)
/** 当前流水线后台任务号：执行中可取消，与脚本/场景/矩阵保持同一范式。 */
const pipelineTaskId = ref<number | null>(null)
const cancellingPipeline = ref(false)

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
    case 'approved':
      return { text: '评审通过', type: 'success' }
    case 'rejected':
      return { text: '评审驳回', type: 'danger' }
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

async function loadRequirementAttachments(id: number | null): Promise<void> {
  requirementAttachments.value = []
  if (!id) return
  try {
    const result = await attachmentApi.list('requirement', id)
    requirementAttachments.value = result.list
  } catch {
    requirementAttachments.value = []
  }
}

let requirementLoadSeq = 0

/**
 * keepSelection＝返回本页时的增量刷新：不能把用户已选的需求连带清掉。
 *
 * 不预先清空选中项：页面初始化与项目切换可能同时触发多次加载，先清空会让
 * 「刚选中就被后到的加载清掉」。新列表回来后由 resync 按 id 判断是否还存在，
 * 切项目时旧需求自然落不到新列表里再清空。
 */
async function loadRequirements(keepSelection = false): Promise<void> {
  const pid = appStore.currentProjectId
  const previous = keepSelection
    ? requirementOptions.value.find((item) => item.id === selectedRequirementId.value)
    : undefined
  if (!pid) {
    requirementOptions.value = []
    selectedRequirementId.value = null
    return
  }
  const seq = ++requirementLoadSeq
  requirementsLoading.value = true
  try {
    const page = await requirementApi.list({ projectId: pid, pageSize: 100 })
    // 过期响应（项目已切走 / 已有更新的加载）直接丢弃，避免覆盖新列表
    if (seq !== requirementLoadSeq || pid !== appStore.currentProjectId) return
    requirementOptions.value = page.list ?? []
    await resyncSelectedRequirement(previous)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载需求失败')
  } finally {
    if (seq === requirementLoadSeq) requirementsLoading.value = false
  }
}

async function resyncSelectedRequirement(
  previous: Requirement | undefined,
): Promise<void> {
  const id = selectedRequirementId.value
  if (id == null) return
  const latest = requirementOptions.value.find((item) => item.id === id)
  if (!latest) {
    selectedRequirementId.value = null
    return
  }
  // 用户没手动改过目标版本时才跟随需求，否则会把他在本页的选择覆盖掉
  if (previous && (previous.versionId ?? null) === selectedVersionId.value) {
    selectedVersionId.value = latest.versionId ?? null
  }
  await loadRequirementAttachments(id)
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

const reqDataProjectId = ref<number | null>(null)

async function ensureRequirementData(): Promise<void> {
  await Promise.all([loadRequirements(), loadRuns(), loadVersionOptions()])
  reqDataProjectId.value = appStore.currentProjectId
}

/** 增量重拉：只补数据、不清用户已填的表单。 */
async function refreshRequirementScope(): Promise<void> {
  await Promise.all([
    loadRequirements(true),
    loadVersionOptions(),
    loadRuns(),
    labStore.loadModuleOptions(appStore.currentProjectId ?? undefined),
  ])
  reqDataProjectId.value = appStore.currentProjectId
}

const attachmentCounts = computed(() => ({
  files: requirementAttachments.value.filter((item) => item.kind === 'file').length,
  images: requirementAttachments.value.filter((item) => item.kind === 'image').length,
}))

interface AttachmentSummary {
  files: Array<{ fileName: string; chars?: number }>
  images: Array<{ fileName: string }>
  notes: string[]
}

const attachmentEvidence = computed<AttachmentSummary | null>(() => {
  const raw = selectedRun.value?.input?.attachments
  if (!raw || typeof raw !== 'object') return null
  const summary = raw as Partial<AttachmentSummary>
  if (!Array.isArray(summary.files) && !Array.isArray(summary.images)) return null
  return {
    files: Array.isArray(summary.files) ? summary.files : [],
    images: Array.isArray(summary.images) ? summary.images : [],
    notes: Array.isArray(summary.notes) ? summary.notes : [],
  }
})

watch(selectedRequirementId, async (id) => {
  const matched = requirementOptions.value.find((item) => item.id === id)
  selectedVersionId.value = matched?.versionId ?? null
  await loadRequirementAttachments(id)
})

async function selectRun(run: { id: number }): Promise<void> {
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

// ---------------- 审阅工作台入口 ----------------

const reviewVisible = ref(false)

const canOpenReview = computed(() => {
  const status = selectedRun.value?.status
  return status === 'awaiting_review' || status === 'approved'
    || status === 'rejected' || status === 'adopted' || status === 'failed'
})

const gateBlockedSelected = computed(() => {
  const run = selectedRun.value
  if (!run || run.status !== 'failed') return false
  const gate = run.gate as { passed?: boolean } | undefined
  return gate?.passed === false
})

async function jumpToParentRun(): Promise<void> {
  const parentId = selectedRun.value?.parentRunId
  if (parentId) await selectRun({ id: parentId })
}

async function waiveGateQuick(): Promise<void> {
  const run = selectedRun.value
  if (!run) return
  try {
    const { value } = await ElMessageBox.prompt('填写豁免理由（会写入审计）', '覆盖门禁豁免', {
      confirmButtonText: '豁免并转入审核',
      cancelButtonText: '取消',
      inputPlaceholder: '例如：低优测试点本期不覆盖，已人工确认',
      inputValidator: (text: string) => (text.trim() ? true : '请填写豁免理由'),
    })
    actionLoading.value = true
    selectedRun.value = await labApi.waivePipelineGate(run.id, run.projectId, value)
    await loadRuns()
    ElMessage.success('已豁免并转入人工审核')
  } catch (err) {
    if (err !== 'cancel') ElMessage.error(err instanceof Error ? err.message : '豁免失败')
  } finally {
    actionLoading.value = false
  }
}

async function onWorkbenchUpdated(run: PipelineRun): Promise<void> {
  if (selectedRun.value?.id === run.id) selectedRun.value = run
  await loadRuns()
}

async function onWorkbenchRerun(run: PipelineRun): Promise<void> {
  await loadRuns()
  await selectRun(run)
  reviewVisible.value = true
}

/** 需求页「查看运行」跳过来时按 query 选中运行；用完摘掉 runId，避免再次激活时覆盖用户当前选择。 */
async function applyRunQuery(): Promise<void> {
  const requirementId = Number(route.query.requirementId ?? 0)
  const runId = Number(route.query.runId ?? 0)
  if (requirementId) selectedRequirementId.value = requirementId
  if (!runId) return
  await selectRun({ id: runId })
  const query = { ...route.query }
  delete query.runId
  await router.replace({ path: route.path, query })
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
    const resp = await labApi.startPipeline({
      projectId: pid,
      requirementId: selectedRequirementId.value,
      gateMode: gateMode.value,
      caseTypes: [...caseTypes.value],
      count: caseCount.value,
      versionId: selectedVersionId.value,
      dedupMode: dedupMode.value || null,
      async: true,
    })
    // 长任务统一范式：后端入队返回任务号，这里轮询到完成后再打开运行
    if ('queued' in resp) {
      pipelineTaskId.value = Number(resp.task.id)
    }
    const run = 'queued' in resp ? await waitPipelineTask(Number(resp.task.id), pid) : resp
    if (!run) {
      return
    }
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
    pipelineTaskId.value = null
    cancellingPipeline.value = false
  }
}

/** 取消执行中的流水线任务：后端按任务取消信号逐步停止，已产出的产物保留。 */
async function cancelPipelineTask(): Promise<void> {
  const taskId = pipelineTaskId.value
  if (!taskId) return
  cancellingPipeline.value = true
  try {
    await taskApi.cancel(taskId)
    ElMessage.success('已请求取消，等待任务收尾')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '取消失败')
  } finally {
    cancellingPipeline.value = false
  }
}

/** 轮询流水线任务：成功返回执行详情，失败/取消给出提示并返回 null。 */
async function waitPipelineTask(taskId: number, projectId: number): Promise<PipelineRun | null> {
  for (;;) {
    const task = await taskApi.get(taskId)
    if (['success', 'failed', 'cancelled'].includes(task.status)) {
      if (task.status === 'cancelled') {
        ElMessage.info('流水线已取消')
        return null
      }
      if (task.status !== 'success') {
        ElMessage.error(task.errorMessage || '流水线执行失败')
        return null
      }
      const runId = Number((task.result as { runId?: number } | undefined)?.runId || 0)
      if (!runId) {
        ElMessage.error('任务完成但没有回传流水线运行号')
        return null
      }
      return labApi.pipelineRun(runId, projectId)
    }
    await new Promise((resolve) => setTimeout(resolve, 1500))
  }
}

async function reviewCurrent(decision: 'approved' | 'rejected'): Promise<void> {
  const run = selectedRun.value
  if (!run) return
  let comment = ''
  const rejecting = decision === 'rejected'
  try {
    const result = await ElMessageBox.prompt(
      rejecting
        ? '请填写驳回意见（必填，写清要改什么）'
        : '确认评审通过？通过后可采纳为正式资产。',
      rejecting ? '评审驳回' : '评审通过',
      {
        confirmButtonText: rejecting ? '驳回' : '通过',
        cancelButtonText: '取消',
        inputType: 'textarea',
        inputPlaceholder: rejecting ? '例如：缺少边界与异常用例' : '评审意见（可选）',
        // 驳回意见与全屏审阅保持同一口径：必填
        inputValidator: rejecting
          ? (text: string) => (text.trim() ? true : '请填写驳回意见')
          : undefined,
      },
    )
    comment = (result.value || '').trim()
  } catch {
    return
  }
  actionLoading.value = true
  try {
    selectedRun.value = await labApi.reviewPipelineRun(run.id, run.projectId, {
      decision,
      comment,
    })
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
  // 勾选表只在可采纳状态渲染；有草稿却一条没勾时拦住，后端同样会拒绝空采纳
  const useSelection = canAdoptDrafts.value && caseDraftRows.value.length > 0
  const selectedIndexes = Array.from(
    new Set(draftSelection.value.map((row) => row.draftIndex)),
  ).sort((a, b) => a - b)
  if (useSelection && !selectedIndexes.length) {
    ElMessage.warning('至少勾选一条用例草稿再采纳')
    return
  }
  const plannedCount = useSelection ? selectedIndexes.length : caseDrafts.value.length
  if (!plannedCount) {
    ElMessage.warning('本次运行没有可采纳的用例草稿，请先生成或补充用例后再采纳')
    return
  }
  try {
    await ElMessageBox.confirm(
      `采纳后测试点物化进功能点树、用例草稿转正式用例（草稿不会提前写入）。本次采纳用例 ${plannedCount} 条，是否继续？`,
      '采纳流水线产物',
      { type: 'warning', confirmButtonText: '采纳', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  actionLoading.value = true
  try {
    const updated = await labApi.adoptPipelineRun(
      run.id,
      run.projectId,
      useSelection ? { caseIndexes: selectedIndexes } : {},
    )
    selectedRun.value = updated
    await loadRuns()
    // 采纳新建了正式用例/功能点，导航角标（cases 分区）立即重算
    await badgeStore.load()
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
    selectedRun.value = await labApi.cancelPipelineRun(run.id, run.projectId)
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

// ---------------- 生成去重结论 + 草稿逐条勾选 ----------------

/** 用例草稿表格行：保留下标（采纳时回传 caseIndexes）并贴本次判重命中。 */
interface CaseDraftRow extends PipelineCaseDraft {
  draftIndex: number
  dupSuspect?: LabDedupHit
}

const dedupReport = computed<PipelineDedupReport | null>(() => {
  const payload = artifactPayload('dedup_report')
  if (!payload || typeof payload !== 'object') return null
  const candidate = payload as Partial<PipelineDedupReport>
  if (!candidate.cases || !candidate.testpoints) return null
  return candidate as PipelineDedupReport
})

const dedupCards = computed<Array<{ key: string; title: string; conclusion: LabDedupConclusion }>>(() => {
  const report = dedupReport.value
  if (!report) return []
  return [
    { key: 'cases', title: '用例草稿去重', conclusion: report.cases },
    { key: 'testpoints', title: '测试点去重', conclusion: report.testpoints },
  ]
})

/** 评审通过（含迁移前 pending 主状态的旧数据）才能勾选采纳；其余状态表格只读。 */
const canAdoptDrafts = computed(
  () =>
    (selectedRun.value?.status === 'approved'
      || selectedRun.value?.status === 'awaiting_review') &&
    selectedRun.value?.reviewStatus === 'approved',
)

/**
 * 命中按标题贴行（不用 hit.index）：增量模式摘除后下标会错位，
 * 标题是去重比对主键，同标题副本一起标——宁可多标，不漏标。
 */
const caseDraftRows = computed<CaseDraftRow[]>(() => {
  const hits = (dedupReport.value?.cases.items ?? []).filter((hit) => hit.dropped !== true)
  const byTitle = new Map<string, LabDedupHit>()
  for (const hit of hits) {
    const key = String(hit.title ?? '').trim()
    if (key && !byTitle.has(key)) byTitle.set(key, hit)
  }
  return caseDrafts.value.map((draft, index) => {
    const hit = byTitle.get(String(draft.title ?? '').trim())
    return hit ? { ...draft, draftIndex: index, dupSuspect: hit } : { ...draft, draftIndex: index }
  })
})

const draftSuspectRows = computed(() => caseDraftRows.value.filter((row) => row.dupSuspect))

const draftTable = ref<{
  clearSelection: () => void
  toggleRowSelection: (row: CaseDraftRow, selected: boolean) => void
} | null>(null)
const draftSelection = ref<CaseDraftRow[]>([])
const selectedDraftIndexes = computed(
  () => new Set(draftSelection.value.map((row) => row.draftIndex)),
)

// 按草稿下标比较而非对象引用：caseDraftRows 每次重算都会产生新对象，
// 用 includes 判「是否已勾回」会永远判不到，开关标签就翻不过来。
const draftSuspectsRestored = computed(
  () =>
    draftSuspectRows.value.length > 0 &&
    draftSuspectRows.value.every((row) => selectedDraftIndexes.value.has(row.draftIndex)),
)

function onDraftSelectionChange(rows: CaseDraftRow[]): void {
  draftSelection.value = rows
}

/** 疑似重复默认不勾选：勾的是非命中行。 */
function applyDraftSelection(): void {
  const table = draftTable.value
  if (!table) return
  table.clearSelection()
  for (const row of caseDraftRows.value) {
    table.toggleRowSelection(row, !row.dupSuspect)
  }
}

/** 表格与勾选列都在条件渲染里，实例要等渲染完；重试几轮比赌一次 nextTick 稳。 */
async function applyDraftSelectionWhenMounted(): Promise<void> {
  for (let tick = 0; tick < 5; tick += 1) {
    await nextTick()
    if (draftTable.value) {
      applyDraftSelection()
      return
    }
  }
}

/** 同一个开关负责恢复与反向取消，只动命中行。 */
function toggleDraftSuspects(): void {
  const table = draftTable.value
  if (!table) return
  const pick = !draftSuspectsRestored.value
  for (const row of draftSuspectRows.value) {
    table.toggleRowSelection(row, pick)
  }
  ElMessage.success(
    pick
      ? `已恢复勾选 ${draftSuspectRows.value.length} 条疑似重复`
      : '已取消勾选疑似重复',
  )
}

function dedupSourceText(source?: string): string {
  if (source === 'batch') return '本批次'
  if (source === 'existing') return '库内'
  return source || '-'
}

function similarityPercent(similarity?: number): string {
  return `${Math.round(Number(similarity ?? 0) * 100)}%`
}

function dedupHitTip(hit: LabDedupHit): string {
  const target = hit.matchedTitle || hit.matchedRef || '未知条目'
  return `${hit.reason || '标题或内容高度相似'}｜相似度 ${similarityPercent(hit.similarity)}｜撞于${dedupSourceText(hit.source)}「${target}」`
}

// 切换运行 / 草稿变化 / 评审通过后变为可采纳时，重新按「疑似默认不勾」初始化勾选集
watch(
  [selectedRunId, caseDraftRows, canAdoptDrafts],
  () => {
    if (!canAdoptDrafts.value) return
    void applyDraftSelectionWhenMounted()
  },
  { immediate: true },
)

watch(
  mode,
  (value) => {
    if (value !== 'requirement' || runsLoading.value) return
    // 在自由编排里切过项目时，需求侧数据仍是旧项目的，切回时按项目重新拉取
    const stale = reqDataProjectId.value !== appStore.currentProjectId || !runs.value.length
    if (stale) void ensureRequirementData()
  },
)

watch(
  () => appStore.currentProjectId,
  () => {
    // 项目切换先同步清掉旧项目的需求选择；同项目的重复加载由 loadRequirements 做序号保护
    requirementOptions.value = []
    selectedRequirementId.value = null
    if (mode.value !== 'requirement') {
      reqDataProjectId.value = null
      return
    }
    selectedRun.value = null
    selectedRunId.value = null
    void ensureRequirementData()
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

/** 能力 → 接力执行时可由上一步产出自动填充的变量白名单。 */
const upstreamMap = computed<Record<string, string[]>>(() => {
  const map: Record<string, string[]> = {}
  labStore.capabilities.forEach((item) => {
    if (item.upstreamVariables?.length) {
      map[item.code] = item.upstreamVariables
    }
  })
  return map
})

function optionalOf(step: StepForm): string[] {
  return varMap[step.capability]?.optional ?? []
}

interface StepField {
  field: CapabilityField
  required: boolean
}

/** 多选变量在表单里存成逗号分隔字符串，渲染与提交时再拆回数组。 */
function splitList(value: unknown): string[] {
  return String(value ?? '')
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean)
}

function setMultiValue(step: StepForm, name: string, value: unknown): void {
  step.variables[name] = (Array.isArray(value) ? value : splitList(value)).join(',')
}

/** 提交给模型前把下拉值转成可读文本；多选仍用顿号连接，避免模型把序号当步骤。 */
function buildRunVariables(step: StepForm): Record<string, string> {
  const defs = new Map(
    (CAPABILITY_FORMS[step.capability] ?? []).map((field) => [field.name, field]),
  )
  const variables: Record<string, string> = {}
  Object.entries(step.variables).forEach(([name, value]) => {
    if (!String(value ?? '').trim()) return
    const field = defs.get(name)
    if (!field) {
      variables[name] = String(value)
      return
    }
    if (field.type === 'multiselect') {
      variables[name] = splitList(value)
        .map((item) => optionPromptText(field, item))
        .join('、')
      return
    }
    variables[name] = field.type === 'select'
      ? optionPromptText(field, String(value))
      : String(value)
  })
  return variables
}

/** 联动判断用的上下文：多选字段还原成数组，框架候选项才能按平台收窄。 */
function stepContext(step: StepForm): Record<string, string | string[]> {
  const context: Record<string, string | string[]> = { ...step.variables }
  ;(CAPABILITY_FORMS[step.capability] ?? []).forEach((field) => {
    if (field.type === 'multiselect') {
      context[field.name] = splitList(step.variables[field.name])
    }
  })
  return context
}

/**
 * 步骤要展示的字段：优先用能力表单里的类型定义（下拉 / 多选 / 项目 / 数字），
 * 提示词模板里额外声明的变量没有表单定义时退回文本框，避免丢变量。
 */
function stepFields(step: StepForm): StepField[] {
  const required = new Set(requiredOf(step))
  const optional = new Set(optionalOf(step))
  const defs = CAPABILITY_FORMS[step.capability] ?? []
  const defMap = new Map(defs.map((field) => [field.name, field]))
  const picked: Array<{ name: string; required: boolean }> = []
  defs.forEach((field) => {
    if (required.has(field.name) || optional.has(field.name)) {
      picked.push({ name: field.name, required: required.has(field.name) })
    }
  })
  ;[...required, ...optional].forEach((name) => {
    if (!defMap.has(name)) {
      picked.push({ name, required: required.has(name) })
    }
  })
  return picked
    .map(({ name, required: isRequired }): StepField => ({
      field: defMap.get(name) ?? {
        name,
        label: variableLabel(step.capability, name),
        type: isRequired ? 'textarea' : 'text',
      },
      required: isRequired,
    }))
    .filter(({ field }) => {
      if (!field.dependsOn) return true
      return field.dependsOn.values.includes(String(step.variables[field.dependsOn.field] ?? ''))
    })
}

function fieldPlaceholder(item: StepField): string {
  if (item.field.placeholder) {
    return item.field.placeholder
  }
  const custom = ['select', 'multiselect', 'project'].includes(item.field.type)
  const action = custom ? '选择或输入' : '请输入'
  return item.required ? `${action}${item.field.label}（必填）` : `可选：${item.field.label}`
}

/** 项目名称：下拉列出已有项目，同时允许直接输入新名称。 */
function projectSuggestions(query: string, cb: (items: Array<{ value: string }>) => void): void {
  const keyword = query.trim().toLowerCase()
  cb(
    appStore.projects
      .filter((item) => !keyword || item.name.toLowerCase().includes(keyword))
      .map((item) => ({ value: item.name })),
  )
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

function defaultOf(capability: string, name: string): string {
  return (CAPABILITY_FORMS[capability] ?? []).find((field) => field.name === name)?.defaultValue ?? ''
}

/** 能力变了就换一套变量；保留同名变量里已填的内容，新字段带出表单默认值。 */
function syncVariables(step: StepForm): void {
  const names = [...requiredOf(step), ...optionalOf(step)]
  const next: Record<string, string> = {}
  names.forEach((name) => {
    next[name] = step.variables[name] || defaultOf(step.capability, name)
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

function entryStatusMeta(status: string): {
  text: string
  type: 'info' | 'success' | 'warning'
} {
  if (status === 'published') return { text: '已发布', type: 'success' }
  if (status === 'archived') return { text: '已归档', type: 'warning' }
  return { text: '草稿', type: 'info' }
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
      step.variables[name] = defaultOf(step.capability, name)
    }
  })
}

async function loadEntry(entry: WorkbenchEntry): Promise<void> {
  if (entry.status !== 'draft') {
    ElMessage.warning(
      entry.status === 'archived'
        ? '已归档的编排为终态，不能载入编辑；可复制后新建编排'
        : '已发布的编排为终态，不能载入编辑；如需调整请新建编排',
    )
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

async function archiveEntry(entry: WorkbenchEntry): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `归档编排「${entry.name}」？归档后锁定编辑并移出在用列表，可在状态筛选「已归档」中找回。`,
      '归档编排',
      { type: 'warning', confirmButtonText: '归档', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await workbenchApi.archiveEntry(entry.id)
    if (loadedEntry.value?.id === entry.id) {
      loadedEntry.value = null
    }
    ElMessage.success('已归档')
    await loadEntries()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '归档失败')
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

async function confirmPreflight(options: { confirmReplace?: boolean } = {}): Promise<void> {
  const text = preflightText.value.trim()
  // 从「按计划执行」进来时能力集已由能力路由定好：直接按勾选的能力预检，
  // 不再拿原文重跑一次路由——否则会二次调用模型，结果还可能和勾选对不上。
  const wanted = String(route.query.capabilities ?? '')
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean)
  if (!text && !wanted.length) {
    ElMessage.warning('请先描述要做的事')
    return
  }
  preflighting.value = true
  try {
    const moduleQuery = Number(route.query.moduleId ?? 0)
    const data = await labApi.preflight({
      ...(wanted.length ? { capabilities: wanted } : { text }),
      moduleId: moduleQuery > 0 ? moduleQuery : null,
      projectId: appStore.currentProjectId ?? undefined,
      topK: 3,
      // 与执行侧同口径：接力时第二步起的白名单字段不算缺
      chain: chainExecution.value,
    })
    preflight.value = data
    preflightVisible.value = false
    // AI 实验室「执行前预检」里取消勾选的步骤不再进入本次执行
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
      // 零命中不生成计划：给「换说法或手动选能力」的明确指引，而不是静默留空
      ElMessage.warning(data.zeroHitHint || '没有匹配到候选能力，请换个说法或手动选择能力')
      return
    }
    // 重建步骤会覆盖手工调过的变量：有存量步骤时先问一次，别让人白配。
    // 「按计划执行」自动进来时属于用户明确的重新执行，不再追问。
    if (steps.value.length && options.confirmReplace !== false) {
      try {
        await ElMessageBox.confirm(
          `将按本次预检结果重建步骤：当前 ${steps.value.length} 个步骤及其已填变量会被替换，无法恢复。`,
          '重新生成步骤',
          {
            type: 'warning',
            confirmButtonText: '替换',
            cancelButtonText: '取消',
            distinguishCancelAndClose: true,
          },
        )
      } catch {
        return
      }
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
      chain: chainExecution.value,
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
    // 带上功能点：否则「功能点未启用」这类阻断在体检结果里会凭空消失
    const moduleId = steps.value.find((step) => step.moduleId)?.moduleId
      ?? (Number(route.query.moduleId ?? 0) || null)
    preflight.value = await labApi.preflight({
      capabilities,
      variables,
      moduleId,
      projectId: appStore.currentProjectId ?? undefined,
      chain: chainExecution.value,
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
  const taskId = runTaskId.value
  if (!taskId) {
    // 没拿到任务号就不要回落到「全局取消」：那会把同机其它会话的顺序执行一起停掉
    ElMessage.info('任务还没开始，无需停止')
    return
  }
  stopping.value = true
  try {
    await taskApi.cancel(taskId)
    ElMessage.warning('已请求停止，当前步骤跑完后结束')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '停止失败')
  } finally {
    stopping.value = false
  }
}

/** 轮询本次顺序执行任务：按步数推进进度条，终态后取回轨迹。 */
async function waitCompositeTask(taskId: number): Promise<PipelineResult | null> {
  for (;;) {
    const task = await taskApi.get(taskId)
    runProgress.value = Math.max(runProgress.value, Number(task.progress ?? 0))
    if (['success', 'failed', 'cancelled'].includes(task.status)) {
      if (task.status === 'cancelled') {
        ElMessage.info('流水线已取消')
        return null
      }
      const payload = task.result as unknown as PipelineResult | undefined
      if (task.status === 'success' && payload?.status) {
        return payload
      }
      ElMessage.error(task.errorMessage || '流水线执行失败')
      return payload?.steps ? payload : null
    }
    await new Promise((resolve) => setTimeout(resolve, 1500))
  }
}

async function run(options: { retryOf?: number } = {}): Promise<void> {
  if (!steps.value.length) {
    ElMessage.warning('至少要有一个步骤')
    return
  }
  // 只重跑失败步：已成功的步骤沿用上次产出（后端复用，不再调模型），这里也不拦它的必填
  const retryOf = options.retryOf
  const reused = retryOf ? reusedOrders(result.value) : new Set<number>()
  const missing: string[] = []
  steps.value.forEach((step, index) => {
    if (reused.has(index + 1)) return
    // 接力执行时，白名单字段会由运行时用上一步产出补齐，这里不能再拦
    const relayed = chainExecution.value && index > 0
      ? new Set(upstreamMap.value[step.capability] ?? [])
      : new Set<string>()
    requiredOf(step).forEach((name) => {
      if (relayed.has(name)) return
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
  // 没选项目不硬拦（本地草稿场景仍要能跑），但要说清后果并二次确认
  if (!appStore.currentProjectId && !retryOf) {
    try {
      await ElMessageBox.confirm(
        '当前未选择项目：本次产物不会归入任何项目，按项目过滤的待审池、历史产出和统计都看不到。确定继续执行？',
        '未选择项目',
        { confirmButtonText: '仍然执行', cancelButtonText: '去选项目', type: 'warning' },
      )
    } catch {
      return
    }
  }
  if (!(await aiGuard.ensureExternalConfirmed())) {
    return
  }
  // 每次执行都只展示本次轨迹；请求失败时由 runError 就地说明并提供重试。
  result.value = null
  runError.value = ''
  runTaskId.value = null
  runProgress.value = 0
  running.value = true
  try {
    const payload = steps.value.map((step) => ({
      capability: step.capability,
      name: step.name || labelOf(step.capability),
      moduleId: step.moduleId,
      variables: buildRunVariables(step),
    }))
    const resp = await labApi.compositeRun({
      steps: payload,
      title: steps.value.map((step) => step.name || labelOf(step.capability)).join(' → '),
      projectId: appStore.currentProjectId ?? undefined,
      moduleId: labStore.currentModuleId,
      continueOnError: continueOnError.value,
      // 接力执行：第二步起用上一步产出填白名单变量（手填优先）
      chain: chainExecution.value,
      // 长任务范式：入队拿任务号，轮询进度与结果，可按时停
      async: true,
      // 只重跑失败步：后端复用上次成功步骤的产出，只跑失败/跳过的步骤
      retryOf: retryOf ?? undefined,
      // 从「按计划执行」进来时带着能力路由出处，落进每条执行记录供产物页追溯
      route: routeTrace.value.length ? routeTrace.value : undefined,
    })
    if ('queued' in resp) {
      runTaskId.value = Number(resp.task.id)
    }
    // 同步兜底：老接口/旧 mock 直接回结果时照旧渲染
    const outcome = 'queued' in resp
      ? await waitCompositeTask(Number(resp.task.id))
      : resp
    if (outcome) {
      result.value = outcome
    }
    const status = outcome?.status
    if (status === 'success') {
      ElMessage.success('流水线执行完成')
    } else if (status === 'cancelled') {
      ElMessage.warning('流水线已取消')
    } else if (status) {
      const failedStep = outcome?.steps.find((step) => step.status === 'failed')
      ElMessage.error(
        failedStep
          ? `第 ${failedStep.order} 步「${failedStep.stepName || failedStep.label}」失败：${failedStep.errorMessage || '未返回原因'}`
          : `流水线执行失败：${outcome?.errorMessage || '存在失败步骤'}`,
      )
    }
  } catch (err) {
    runError.value = runErrorText(err)
    ElMessage.error(runError.value)
  } finally {
    running.value = false
    runTaskId.value = null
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
    path: '/assets/nodes',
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
  void router.push({
    path: `/lab/${step.capability}`,
    // from 只用于回程按钮：产物页要能一键回到本次流水线，而不是回实验室重找
    query: { recordId: String(step.recordId), from: 'pipeline' },
  })
}

// 切项目后步骤里的功能点归属属于上一个项目：继续执行会把产物落错项目，
// 这里直接清空草稿并要求重新预检，避免带着旧 moduleId 跑。
watch(
  () => appStore.currentProjectId,
  (next, prev) => {
    if (next === prev) return
    if (!steps.value.length) return
    steps.value = []
    preflight.value = null
    result.value = null
    runError.value = ''
    void labStore.loadModuleOptions(next ?? undefined)
    ElMessage.info('已切换项目，当前步骤已清空，请重新预检生成')
  },
)

onMounted(async () => {
  await appStore.ensureProjects()
  await labStore.loadCapabilities()
  await labStore.loadModuleOptions(appStore.currentProjectId ?? undefined)
  const codes = labStore.capabilities
    .map((item) => item.promptCode)
    .filter((code): code is string => Boolean(code))
  await loadMany(codes)
  // 变量清单要等全部回填后再放行后续预检/执行：否则「缺必填」校验会因 varMap 为空被静默跳过
  await Promise.all(codes.map(async (code) => {
    const vars = await variablesOf(code)
    const owner = labStore.capabilities.find((item) => item.promptCode === code)
    if (owner) {
      varMap[owner.code] = vars
    }
  }))
  await loadEntries()
  if (mode.value === 'requirement') {
    await ensureRequirementData()
    await applyRunQuery()
  }
  await applyAutoQuery()
})

/** 深链签名：同一份「原文/能力集/功能点」只自动预检一次，避免重复扣额度。 */
function autoQuerySignature(): string {
  return [
    String(route.query.textToken ?? route.query.text ?? ''),
    String(route.query.capabilities ?? ''),
    String(route.query.moduleId ?? ''),
  ].join('|')
}
let handledAutoSignature = ''

/**
 * 「按计划执行」落下的是 `auto=1`：既要在首次挂载时跑，也要在页面被 keep-alive
 * 缓存后再次进入时跑（onMounted 只执行一次），所以两边都调这里。
 */
async function applyAutoQuery(): Promise<void> {
  if (mode.value !== 'free' || route.query.auto !== '1') return
  // 原文不在 URL 里：新链接只带短 token，旧链接仍是 ?text=，两种都还原
  const text = resolveRequirementText(route.query)
  if (!text.trim()) return
  const signature = autoQuerySignature()
  if (signature === handledAutoSignature) return
  handledAutoSignature = signature
  preflightText.value = text
  await confirmPreflight({ confirmReplace: false })
}

let activatedOnce = false
onActivated(() => {
  // 页面被 keep-alive 按路径缓存，从需求/功能点页返回不会重新挂载：不重拉就看不到刚新增的资产
  if (!activatedOnce) {
    activatedOnce = true
    return
  }
  syncModeFromQuery()
  if (mode.value !== 'requirement') {
    reqDataProjectId.value = null
    void labStore.loadModuleOptions(appStore.currentProjectId ?? undefined)
    // 第二次「按计划执行」不会重新挂载：这里补上自动预检，否则旧步骤会一直留着
    void applyAutoQuery()
    return
  }
  void refreshRequirementScope()
  void applyRunQuery()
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

.saved-entry__title {
  display: flex;
  align-items: center;
  gap: 6px;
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

.step-field {
  width: 100%;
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

.pipeline-run-progress {
  display: flex;
  flex-direction: column;
  gap: 6px;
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

.req-select__header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-size: 12px;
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

.req-dedup-grid {
  display: grid;
  grid-template-columns: 1fr;
  gap: 10px;
}

@media (min-width: 1180px) {
  .req-dedup-grid {
    grid-template-columns: 1fr 1fr;
  }
}

.req-dedup-card {
  border: 1px solid var(--aitp-border);
  border-radius: 8px;
  padding: 10px;
  background: var(--aitp-subtle);
}

.req-dedup-card__head {
  display: flex;
  align-items: center;
  gap: 8px;
  font-weight: 600;
  font-size: 13px;
  margin-bottom: 8px;
}

.req-dedup-card__alert {
  margin-bottom: 8px;
}

.req-dedup-card__metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  font-size: 12px;
  margin-bottom: 6px;
}

.req-dedup-card__metrics strong {
  font-size: 14px;
}

.req-dedup-card__notes {
  margin: 0 0 8px;
  padding-left: 18px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--el-color-warning);
}

.req-draft-dedup {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 8px 10px;
  margin-bottom: 8px;
  border: 1px solid var(--aitp-border);
  border-radius: 6px;
  background: color-mix(in srgb, var(--el-color-warning) 6%, var(--aitp-panel));
}

.req-draft-dedup__text {
  flex: 1;
  font-size: 12px;
  line-height: 1.6;
}

.req-draft-title {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
</style>
