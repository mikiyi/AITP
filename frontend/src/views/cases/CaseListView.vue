<template>
  <div class="page">
    <div class="page-header case-page-header">
      <h2 class="page-title">测试用例</h2>
      <div class="toolbar case-page-header__main" style="margin: 0">
        <el-radio-group v-model="viewMode" size="small" @change="onViewModeChange">
          <el-radio-button value="list">列表</el-radio-button>
          <el-radio-button value="mindmap">脑图</el-radio-button>
        </el-radio-group>
        <ProjectSwitcher />
      </div>
    </div>

    <div class="case-actions">
      <div class="case-actions__group">
        <el-button :icon="Upload" @click="openImport">导入用例</el-button>
        <BaseExportMenu
          :formats="['xlsx', 'csv', 'json']"
          :resolve-url="resolveExportUrl"
          :guard="exportGuard"
        />
        <el-button :icon="DataAnalysis" @click="openCoverage">覆盖矩阵</el-button>
        <el-button :icon="DocumentChecked" @click="openQuality">质量体检</el-button>
        <el-tooltip content="先勾选列表最左侧的复选框，可多选后一起修订" placement="bottom">
          <el-button :icon="MagicStick" @click="openPatch">AI 修订</el-button>
        </el-tooltip>
        <el-button :icon="Aim" @click="openRiskSelection">智能选测</el-button>
      </div>
      <el-button class="case-actions__primary" type="primary" :icon="Plus" @click="openCreate">新建用例</el-button>
    </div>

    <el-alert
      v-if="riskFilterIds.length"
      class="risk-filter-hint"
      type="success"
      :closable="false"
      show-icon
    >
      <template #default>
        已按智能选测结果筛选 {{ riskFilterIds.length }} 条。
        <el-button link type="primary" @click="clearRiskFilter">清除筛选</el-button>
      </template>
    </el-alert>

    <div class="case-layout">
      <div class="panel panel-pad case-nav">
        <h3 class="case-nav__title">
          测试点
          <el-tag size="small" effect="plain">{{ caseTotal }} 条</el-tag>
        </h3>
        <el-input
          v-model="moduleKeyword"
          size="small"
          placeholder="过滤测试点"
          clearable
          class="case-nav__filter"
        />
        <ModuleTree
          ref="moduleNavRef"
          v-loading="moduleNavLoading"
          :nodes="moduleNavNodes"
          :max-height="420"
          :keyword="moduleKeyword"
          :active-query="activeModuleQuery"
          :count-of="navCountOf"
          :query-of="navQueryOf"
          :load-cases="loadNodeCases"
          :empty-text="hasModuleNodes ? '没有匹配的测试点' : '该项目还没有测试点'"
          @select="onModuleNodeClick"
          @open-case="openCaseDetail"
        />
        <p class="case-nav__hint muted">节点数字含下级测试点的用例数，点击筛选，再点一次取消</p>
      </div>

      <div class="panel panel-pad">
        <CaseMindmapPanel
          v-if="viewMode === 'mindmap'"
          :nodes="moduleNavNodes"
          :cases="mindmapCases"
          :truncated="mindmapTruncated"
          :case-limit="MINDMAP_CASE_LIMIT"
          @open="openCaseDetailById"
        />
        <BaseProTable
          v-else
          ref="tableRef"
          :columns="columns"
          :fetcher="fetcher"
          :search-fields="searchFields"
          :extra-query="extraQuery"
          selectable
          sync-query
          @row-click="onRowClick"
          @filters-reset="clearModuleNav"
        >
          <template #batch="{ rows }">
            <el-button
              size="small"
              type="primary"
              plain
              :disabled="!rows.length"
              :loading="runLaunching"
              @click="openRunDialog(rows)"
            >
              发起测试轮次
            </el-button>
            <el-button size="small" type="success" plain :loading="batchKnowledge" @click="batchAddKnowledge(rows)">
              批量加入知识库
            </el-button>
            <el-button size="small" type="danger" plain :loading="batchRemoving" @click="batchRemove(rows)">
              批量删除
            </el-button>
          </template>
          <template #caseType="{ row }">
            <el-tag size="small" effect="plain">{{ caseTypeLabel(row.caseType) }}</el-tag>
          </template>
          <template #priority="{ row }">
            <el-tag :type="priorityTag(row.priority)" size="small" effect="plain">{{ row.priority }}</el-tag>
          </template>
          <template #status="{ row }">
            <el-tag :type="statusTag(row.status)" size="small" effect="plain">
              {{ statusLabel(row.status) }}
            </el-tag>
          </template>
          <template #moduleId="{ row }">
            {{ moduleName(row.moduleId) }}
          </template>
          <template #actions="{ row }">
            <el-button link type="primary" @click.stop="openEdit(row)">编辑</el-button>
            <el-button link type="success" @click.stop="openKnowledge(row)">加入知识库</el-button>
            <el-button link type="danger" @click.stop="remove(row)">删除</el-button>
          </template>
        </BaseProTable>
      </div>
    </div>

    <el-dialog v-model="dialogVisible" :title="editing ? '编辑用例' : '新建用例'" width="720px" top="4vh">
      <el-form :model="form" label-width="90px">
        <el-form-item label="标题" required>
          <el-input v-model="form.title" placeholder="格式：场景-条件-预期" />
        </el-form-item>
        <el-form-item label="项目" required>
          <el-select v-model="form.projectId" placeholder="选择项目" @change="onProjectChange">
            <el-option v-for="item in appStore.projects" :key="item.id" :label="item.name" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="版本">
          <el-select v-model="form.versionId" placeholder="选择版本" clearable filterable style="width: 100%">
            <el-option v-for="item in formVersionOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="测试点">
          <el-select v-model="form.moduleId" placeholder="选择测试点" clearable filterable :loading="formModuleLoading">
            <el-option v-for="item in formModuleOptions" :key="item.id" :label="item.path" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="需求">
          <el-select v-model="form.requirementId" placeholder="选择需求" clearable filterable>
            <el-option v-for="item in formRequirementOptions" :key="item.id" :label="item.title" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="用例类型">
          <el-select v-model="form.caseType">
            <el-option v-for="item in caseTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="优先级">
          <el-select v-model="form.priority">
            <el-option v-for="p in CASE_PRIORITY_OPTIONS" :key="p.value" :label="p.label" :value="p.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="前置条件">
          <el-input v-model="form.preconditions" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="操作步骤">
          <div class="multiline-editor">
            <el-input
              v-model="form.stepsText"
              type="textarea"
              :rows="6"
              placeholder="每行一条操作步骤，支持换行；操作与预期分框填写，不要混写"
            />
            <div class="multiline-editor__meta">
              <span class="muted">{{ stepLineCount }} 行步骤</span>
              <span v-if="pairMismatch" class="multiline-editor__warn">
                步骤 {{ stepLineCount }} 行 / 预期 {{ expectedLineCount }} 行：按行号配对，缺的预期留空
              </span>
              <span v-else class="muted">与「预期结果」按行号一一对应</span>
            </div>
          </div>
        </el-form-item>
        <el-form-item label="预期结果">
          <div class="multiline-editor">
            <el-input
              v-model="form.expectedText"
              type="textarea"
              :rows="6"
              placeholder="每行一条预期结果，与操作步骤按行号对应，支持换行"
            />
            <div class="multiline-editor__meta">
              <span class="muted">{{ expectedLineCount }} 行预期</span>
            </div>
          </div>
        </el-form-item>
        <el-form-item label="标签">
          <el-input v-model="form.tags" placeholder="逗号分隔" />
        </el-form-item>
        <el-form-item v-if="extraFields.length" label="扩展字段">
          <div class="extra-editor">
            <div
              v-for="field in extraFields"
              :key="field.key"
              class="extra-row"
              :class="{ 'extra-row--data': field.key === '测试数据' }"
            >
              <span class="extra-label">{{ field.label }}</span>
              <div v-if="field.key === '测试数据'" class="test-data-editor">
                <el-input
                  v-model="form.extra[field.key]"
                  type="textarea"
                  :rows="3"
                  placeholder="直接填写测试数据、填本地文件路径（.txt / .csv / .xlsx / .xls / .json / .sql），或写 pool:<数据池名称> 复用共享数据"
                />
                <div class="test-data-editor__bar">
                  <el-button size="small" :loading="previewLoading" @click="previewTestData">解析预览</el-button>
                  <el-tag v-if="testDataPreview" size="small" effect="plain" :type="testDataPreview.kind === 'empty' ? 'info' : 'success'">
                    {{ testDataPreviewLabel }}
                  </el-tag>
                  <span class="muted test-data-editor__hint">自动化 / 性能执行自动消费该数据</span>
                </div>
                <div v-if="testDataPreview && testDataPreview.sampleRows.length" class="test-data-editor__sample">
                  <div v-for="(row, i) in testDataPreview.sampleRows" :key="i" class="test-data-editor__row text-mono">
                    {{ row.join(' | ') }}
                  </div>
                </div>
                <div v-else-if="testDataPreview && testDataPreview.textSample" class="test-data-editor__sample text-mono">
                  {{ testDataPreview.textSample }}
                </div>
              </div>
              <el-input v-else v-model="form.extra[field.key]" :placeholder="field.placeholder" style="flex: 1" />
            </div>
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="importVisible" title="导入用例" width="760px" class="case-import-dialog">
      <el-upload
        drag
        :auto-upload="false"
        :limit="1"
        accept=".xlsx,.csv,.json"
        :on-change="onFileChange"
        :on-remove="onFileRemove"
        :file-list="fileList"
      >
        <el-icon class="el-icon--upload"><UploadFilled /></el-icon>
        <div class="el-upload__text">拖拽 xlsx / csv / json 文件到此处，或<em>点击选择</em></div>
      </el-upload>
      <p class="muted import-hint">
        导入前请确保已在「项目」中选择目标项目。选择文件后会先预览，确认后才写入；编号冲突的用例会自动重排编号。
      </p>
      <p v-if="importPreviewing" class="muted import-hint">正在解析文件并生成预览…</p>

      <div v-if="importPreview" class="import-preview" v-loading="importPreviewing">
        <div class="import-preview__summary">
          <el-tag size="small" effect="plain">{{ (importPreview.format || '').toUpperCase() }}</el-tag>
          <span>共 {{ importPreview.summary.total }} 行</span>
          <span class="import-preview__ok">新增 {{ importPreview.summary.created }}</span>
          <span class="import-preview__bad">失败 {{ importPreview.summary.failed }}</span>
          <span class="muted">跳过 {{ importPreview.summary.skipped }}</span>
          <span class="muted">重排编号 {{ importPreview.summary.renumbered }}</span>
        </div>
        <el-table :data="importPreview.rows" size="small" border max-height="280">
          <el-table-column prop="line" label="行号" width="64" align="right" />
          <el-table-column label="动作" width="90">
            <template #default="{ row }">
              <el-tag size="small" :type="importActionTag(row.action)" effect="plain">
                {{ importActionLabel(row.action) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="title" label="标题" min-width="180" show-overflow-tooltip />
          <el-table-column prop="caseNo" label="编号" width="120" />
          <el-table-column prop="reason" label="问题" min-width="180" show-overflow-tooltip />
        </el-table>
        <p v-if="importPreview.truncated" class="muted import-hint">
          预览最多展示 200 行，确认导入仍会处理文件内全部行。
        </p>
      </div>
      <template #footer>
        <el-button @click="closeImport">取消</el-button>
        <el-button
          type="primary"
          :loading="importing"
          :disabled="!importPreview || importPreviewing"
          @click="doImport"
        >
          确认导入
        </el-button>
      </template>
    </el-dialog>

    <el-drawer
      v-model="qualityVisible"
      title="用例质量体检"
      size="820px"
      class="case-quality-drawer"
    >
      <div v-loading="qualityLoading">
        <template v-if="quality">
          <div class="quality-summary">
            <div class="quality-score">
              <span>评分</span>
              <strong>{{ quality.score }}</strong>
            </div>
            <el-tag :type="qualityGradeTag(quality.grade)" effect="dark">等级 {{ quality.grade }}</el-tag>
            <div class="quality-metric">
              <span>检查用例</span>
              <strong>{{ quality.checked }}</strong>
            </div>
            <div class="quality-metric">
              <span>问题总数</span>
              <strong>{{ quality.issueCount }}</strong>
            </div>
            <div class="quality-metric bad">
              <span>高危</span>
              <strong>{{ quality.severity.high }}</strong>
            </div>
            <div class="quality-metric warn">
              <span>中危</span>
              <strong>{{ quality.severity.medium }}</strong>
            </div>
            <div class="quality-metric">
              <span>低危</span>
              <strong>{{ quality.severity.low }}</strong>
            </div>
          </div>

          <div class="quality-toolbar">
            <el-radio-group v-model="qualitySeverity" size="small">
              <el-radio-button value="">全部</el-radio-button>
              <el-radio-button value="high">高危</el-radio-button>
              <el-radio-button value="medium">中危</el-radio-button>
              <el-radio-button value="low">低危</el-radio-button>
            </el-radio-group>
            <span class="muted">点击行打开用例详情</span>
          </div>

          <el-table
            :data="filteredQualityIssues"
            size="small"
            border
            max-height="520"
            row-key="caseId"
            @row-click="openQualityIssue"
          >
            <el-table-column prop="caseNo" label="用例编号" width="120" />
            <el-table-column prop="title" label="标题" min-width="180" show-overflow-tooltip />
            <el-table-column prop="label" label="问题" width="140" show-overflow-tooltip />
            <el-table-column label="级别" width="86">
              <template #default="{ row }">
                <el-tag size="small" :type="severityTag(row.severity)" effect="plain">
                  {{ row.severityLabel }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="detail" label="说明" min-width="220" show-overflow-tooltip />
            <template #empty>
              <span class="muted">当前筛选下没有质量问题</span>
            </template>
          </el-table>

          <el-alert
            :title="quality.recommendation"
            type="info"
            :closable="false"
            show-icon
            class="quality-recommend"
          />
        </template>
      </div>
      <template #footer>
        <el-button @click="qualityVisible = false">关闭</el-button>
        <el-button type="primary" :loading="qualityLoading" @click="loadQuality">刷新</el-button>
      </template>
    </el-drawer>

    <el-dialog
      v-model="patchDialogVisible"
      title="AI 修订"
      width="560px"
      class="case-patch-form"
      @closed="onPatchClosed"
    >
      <el-alert
        type="info"
        :closable="false"
        show-icon
        :title="`已选 ${patchCaseIds.length} 条用例，AI 只产出待审修订，不会直接改用例`"
        style="margin-bottom: 12px"
      />
      <el-form label-width="90px">
        <el-form-item label="修订指令" required>
          <el-input
            v-model="patchInstruction"
            type="textarea"
            :rows="4"
            placeholder="例如：把步骤拆得更细，并补齐可验证的预期结果"
          />
        </el-form-item>
        <el-form-item label="参考附件">
          <AiAttachmentInput ref="patchAttachmentRef" v-model:attachment-ids="patchAttachmentIds" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="patchDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="patchGenerating" @click="submitPatch">生成修订</el-button>
      </template>
    </el-dialog>

    <el-drawer
      v-model="patchDetailVisible"
      :title="patchDetail ? `修订批次 ${patchDetail.patchNo}` : '修订详情'"
      size="860px"
      class="case-patch-dialog"
    >
      <div v-loading="patchLoading">
        <template v-if="patchDetail">
          <div class="patch-head">
            <el-tag size="small" :type="patchStatusTag(patchDetail.status)" effect="plain">
              {{ patchDetail.statusLabel }}
            </el-tag>
            <span class="muted">待审 {{ patchDetail.counts.pending ?? 0 }} · 已采纳 {{ patchDetail.counts.applied ?? 0 }} · 已忽略 {{ patchDetail.counts.dismissed ?? 0 }}</span>
          </div>
          <p class="patch-instruction">指令：{{ patchDetail.instruction || '-' }}</p>

          <div v-for="item in patchDetail.items" :key="item.id" class="patch-item">
            <div class="patch-item__head">
              <el-button link type="primary" @click="openCaseDetailById(item.caseId)">
                {{ item.caseNo }}
              </el-button>
              <span class="patch-item__title">{{ item.caseTitle }}</span>
              <el-tag size="small" effect="plain">{{ item.actionLabel }}</el-tag>
              <el-tag size="small" effect="plain">{{ item.targetLabel }}</el-tag>
              <el-tag size="small" :type="patchStatusTag(item.status)" effect="plain">
                {{ item.statusLabel }}
              </el-tag>
            </div>
            <p class="patch-item__reason">理由：{{ item.reason || '-' }}</p>
            <pre class="patch-diff">{{ item.diff || '（无差异文本）' }}</pre>
            <div class="patch-item__actions">
              <el-button
                size="small"
                type="primary"
                :disabled="item.status !== 'pending'"
                :loading="patchActing === item.id"
                @click="adoptPatch(item)"
              >采纳</el-button>
              <el-button
                size="small"
                :disabled="item.status !== 'pending'"
                :loading="patchActing === item.id"
                @click="dismissPatch(item)"
              >忽略</el-button>
            </div>
          </div>

          <el-empty v-if="!patchDetail.items.length" description="这一批没有可落地的修订" />
        </template>
      </div>
    </el-drawer>

    <el-dialog v-model="riskDialogVisible" title="智能选测" width="860px" class="risk-selection-dialog">
      <el-form label-width="100px">
        <el-form-item label="变更范围" required>
          <el-input
            v-model="riskScope"
            type="textarea"
            :rows="3"
            placeholder="例如：登录与权限校验改造、支付回调重试"
          />
        </el-form-item>
        <el-form-item label="目标版本">
          <el-select v-model="riskVersionId" placeholder="全部版本" clearable filterable style="width: 100%">
            <el-option v-for="item in versionOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </el-form-item>
      </el-form>

      <div v-if="riskResult" class="risk-result">
        <div class="risk-summary">
          <span>候选 {{ riskResult.total }} 条</span>
          <span>选出 {{ riskResult.selected }} 条</span>
          <el-tag size="small" type="danger" effect="plain">P0 必测 {{ riskResult.mandatoryP0 }}</el-tag>
        </div>
        <el-table
          ref="riskTableRef"
          :data="riskResult.items"
          size="small"
          border
          max-height="360"
          row-key="caseId"
          @selection-change="onRiskSelectionChange"
        >
          <el-table-column type="selection" width="42" reserve-selection />
          <el-table-column label="优先级" width="82">
            <template #default="{ row }">
              <el-tag size="small" :type="priorityTag(row.priority)" effect="plain">{{ row.priority }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="用例" min-width="220">
            <template #default="{ row }">
              <span class="text-mono">{{ row.caseNo }}</span>
              <span class="risk-case-title">{{ row.title }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="score" label="分值" width="76" align="right" />
          <el-table-column label="理由" min-width="260">
            <template #default="{ row }">
              <el-tag
                v-for="reason in row.reasons"
                :key="reason"
                size="small"
                effect="plain"
                class="risk-reason"
              >{{ reason }}</el-tag>
              <span v-if="!row.reasons.length" class="muted">-</span>
            </template>
          </el-table-column>
        </el-table>
        <p class="muted risk-hint">
          “按此筛选列表”只在当前页做本地展示筛选，不会直接创建执行。
        </p>
      </div>
      <el-empty v-else description="填写变更范围后开始选测" :image-size="72" />

      <template #footer>
        <el-button @click="riskDialogVisible = false">关闭</el-button>
        <el-button type="primary" :loading="riskLoading" @click="loadRiskSelection">开始选测</el-button>
        <el-button
          type="success"
          :disabled="!riskResult || !riskSelectedIds.length"
          @click="applyRiskFilter"
        >
          按此筛选列表（{{ riskSelectedIds.length }}）
        </el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="runDialogVisible" title="发起测试轮次" width="620px">
      <el-alert
        type="info"
        show-icon
        :closable="false"
        :title="`已选 ${runCaseIds.length} 条用例，将生成这一轮的执行快照`"
        style="margin-bottom: 12px"
      />
      <el-form label-width="90px">
        <el-form-item label="轮次名称" required>
          <el-input v-model="runForm.name" placeholder="例如：登录模块批量验证" />
        </el-form-item>
        <el-form-item label="轮次类型">
          <el-select v-model="runForm.roundType" placeholder="不指定" clearable style="width: 100%" @change="onRunRoundTypeChange">
            <el-option v-for="t in roundMeta.types" :key="t.value" :label="t.label" :value="t.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="核心目标">
          <el-input v-model="runForm.goal" placeholder="本轮要回答的问题，选类型后自动带出" />
        </el-form-item>
        <el-form-item label="版本">
          <el-select v-model="runForm.versionId" placeholder="不指定版本" clearable filterable style="width: 100%">
            <el-option v-for="item in versionOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="环境">
          <el-select v-model="runForm.envId" placeholder="不指定环境" clearable style="width: 100%">
            <el-option
              v-for="item in runEnvs"
              :key="item.id"
              :label="`${item.name}${item.kindLabel ? `（${item.kindLabel}）` : ''}`"
              :value="item.id"
            />
          </el-select>
          <div v-if="runEnvIsProd" class="muted" style="margin-top: 4px">这是生产环境，发起时会再次确认。</div>
        </el-form-item>
        <el-form-item label="计划时间窗">
          <el-date-picker
            v-model="runForm.plannedRange"
            type="daterange"
            value-format="YYYY-MM-DD"
            range-separator="~"
            start-placeholder="开始日期"
            end-placeholder="结束日期"
            style="width: 100%"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="runDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="runLaunching" @click="launchRun">发起轮次</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="coverageVisible" title="测试点覆盖矩阵" width="900px">
      <el-alert
        v-if="coverageTableRows.length"
        type="info"
        :closable="false"
        show-icon
        :title="coverageSummary"
      />
      <el-table
        :data="coverageTableRows"
        size="small"
        border
        max-height="520"
        class="coverage-table"
        :row-class-name="coverageRowClass"
      >
        <el-table-column prop="path" label="测试点" min-width="260" show-overflow-tooltip />
        <el-table-column prop="caseCount" label="用例数" width="80" align="right" />
        <el-table-column prop="p0Count" label="P0" width="70" align="right" />
        <el-table-column prop="p1Count" label="P1" width="70" align="right" />
        <el-table-column prop="passCount" label="通过" width="70" align="right" />
        <el-table-column prop="failCount" label="失败" width="70" align="right" />
        <el-table-column prop="blockedCount" label="阻塞" width="70" align="right" />
        <el-table-column prop="notExecutedCount" label="未执行" width="80" align="right" />
      </el-table>
      <el-empty v-if="!coverageLoading && !coverageTableRows.length" description="当前项目还没有测试点数据" />
      <template #footer>
        <el-button @click="coverageVisible = false">关闭</el-button>
        <el-button type="primary" :loading="coverageLoading" @click="loadCoverage">刷新</el-button>
      </template>
    </el-dialog>
  </div>

    <AddToKnowledgeDialog
      v-model="knowledgeVisible"
      :title="knowledgePayload.title"
      :content="knowledgePayload.content"
      ref-type="test_case"
      :ref-id="knowledgePayload.refId"
      :ref-label="knowledgePayload.refLabel"
      :module-id="knowledgePayload.moduleId"
    />
</template>

<script setup lang="ts">
import { computed, nextTick, onActivated, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { DataAnalysis, DocumentChecked, Aim, MagicStick, Plus, Upload, UploadFilled } from '@element-plus/icons-vue'
import type { TableInstance, UploadFile, UploadFiles } from 'element-plus'
import BaseProTable, { type ColumnDef, type SearchField, type TableExpose } from '@/components/BaseProTable.vue'
import BaseExportMenu from '@/components/BaseExportMenu.vue'
import AddToKnowledgeDialog from '@/components/AddToKnowledgeDialog.vue'
import AiAttachmentInput from '@/components/AiAttachmentInput.vue'
import ModuleTree, { type ModuleTreeExpose } from '@/components/ModuleTree.vue'
import CaseMindmapPanel from './CaseMindmapPanel.vue'
import ProjectSwitcher from '@/components/ProjectSwitcher.vue'
import { caseApi, knowledgeApi, moduleApi, projectVersionApi, requirementApi, testEnvApi, testRunApi } from '@/api'
import type { PagePayload } from '@/api/request'
import { NODE_CASE_PAGE_SIZE } from '@/composables/useNodeCases'
import type {
  CaseImportPreview,
  CasePatchDetail,
  CasePatchItem,
  CaseQualityIssue,
  CaseQualityResult,
  CaseStep,
  CaseTreeNode,
  ModuleCoverage,
  ModuleCoverageStat,
  ModuleNode,
  ModuleOption,
  Requirement,
  RiskSelectionItem,
  RiskSelectionResult,
  RoundMeta,
  TestCase,
  TestDataPreview,
  TestEnv,
} from '@/api/types'
import { caseTypeText } from '@/utils/format'
import { CASE_PRIORITY_OPTIONS } from '@/constants/enums'
import { useProjectScope } from '@/composables/useProjectScope'
import {
  useProjectExtraQuery,
  useProjectModuleOptions,
  useProjectVersionOptions,
} from '@/composables/useProjectOptions'
import { useAppStore } from '@/stores/app'

const router = useRouter()
const route = useRoute()

const knowledgeVisible = ref(false)
const knowledgePayload = reactive({
  title: '',
  content: '',
  refId: null as number | null,
  refLabel: '',
  moduleId: null as number | null,
})

/** 用例正文整理成 Markdown：前置条件 → 步骤 → 预期结果。 */
function caseMarkdown(row: TestCase): string {
  const lines = [`# ${row.title}`]
  if (row.preconditions) lines.push(`**前置条件**：${row.preconditions}`)
  if (row.steps?.length) {
    lines.push('**测试步骤**\n' + row.steps.map((s, i) => `${i + 1}. ${s.action}`).join('\n'))
  }
  if (row.expectedResult) lines.push('**预期结果**\n' + row.expectedResult)
  if (row.tags) lines.push(`**标签**：${row.tags}`)
  return lines.join('\n\n')
}

function openKnowledge(row: TestCase): void {
  knowledgePayload.title = row.title
  knowledgePayload.content = caseMarkdown(row)
  knowledgePayload.refId = Number(row.id)
  knowledgePayload.refLabel = row.title
  knowledgePayload.moduleId = row.moduleId ?? null
  knowledgeVisible.value = true
}
const appStore = useAppStore()
const tableRef = ref<TableExpose | null>(null)

// ---- 四期专项 H：用例脑图视图（只读，纯前端 ECharts tree）----
const MINDMAP_CASE_LIMIT = 300
const PAGE_SIZE_LIMIT = 100
const viewMode = ref<'list' | 'mindmap'>(route.query.view === 'mindmap' ? 'mindmap' : 'list')
const mindmapCases = ref<TestCase[]>([])
const mindmapTruncated = ref(false)

/** 脑图数据装配：功能点树走 moduleNavNodes，用例按当前项目/版本分页取够上限。 */
async function loadMindmapCases(): Promise<void> {
  const projectId = appStore.currentProjectId
  if (!projectId) {
    mindmapCases.value = []
    mindmapTruncated.value = false
    return
  }
  const versionId = Number(route.query.versionId) || undefined
  try {
    const collected: TestCase[] = []
    for (let pageNum = 1; pageNum <= Math.ceil(MINDMAP_CASE_LIMIT / PAGE_SIZE_LIMIT); pageNum += 1) {
      const page = await caseApi.list({
        projectId, versionId, pageNum, pageSize: PAGE_SIZE_LIMIT,
      })
      // 分页途中项目/版本被切走：旧请求结果作废，避免把别的项目用例塞进当前脑图
      if (appStore.currentProjectId !== projectId
        || (Number(route.query.versionId) || undefined) !== versionId) {
        return
      }
      collected.push(...page.list)
      const total = Number(page.total ?? collected.length)
      if (collected.length >= total) {
        mindmapTruncated.value = total > MINDMAP_CASE_LIMIT
        break
      }
    }
    mindmapCases.value = collected.slice(0, MINDMAP_CASE_LIMIT)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '脑图用例加载失败')
  }
}

function onViewModeChange(value: string | number | boolean): void {
  const mode = value === 'mindmap' ? 'mindmap' : 'list'
  void router.replace({
    query: { ...route.query, view: mode === 'mindmap' ? 'mindmap' : undefined },
  })
  if (mode === 'mindmap') {
    void loadMindmapCases()
  }
}

function openCaseDetailById(caseId: number): void {
  void router.push(`/test-cases/${caseId}`)
}

const caseTypeOptions = [
  { label: '功能测试', value: 'functional' },
  { label: '接口测试', value: 'interface' },
  { label: '边界测试', value: 'boundary' },
  { label: '安全测试', value: 'security' },
  { label: 'UI 测试', value: 'ui' },
  { label: '异常测试', value: 'exception' },
]

const caseStatusOptions = [
  { label: '未执行', value: 'not_executed' },
  { label: '通过', value: 'pass' },
  { label: '失败', value: 'fail' },
  { label: '阻塞', value: 'blocked' },
]

interface ExtraField {
  key: string
  label: string
  placeholder: string
}

/** 各用例类型在 xlsx 里的专属列，对应导出器读取的 extra 字段名。 */
const EXTRA_FIELDS: Record<string, ExtraField[]> = {
  functional: [
    { key: '测试数据', label: '测试数据', placeholder: '' },
    { key: '执行时间', label: '执行时间', placeholder: '' },
    { key: '备注', label: '备注', placeholder: '' },
  ],
  interface: [
    { key: '模块/接口名', label: '模块/接口名', placeholder: '' },
    { key: '接口URL', label: '接口URL', placeholder: 'https://' },
    { key: '请求方式', label: '请求方式', placeholder: 'GET/POST' },
    { key: 'token/鉴权方式', label: '鉴权方式', placeholder: 'Bearer Token' },
    { key: '请求头', label: '请求头', placeholder: 'JSON' },
    { key: '请求参数', label: '请求参数', placeholder: 'Query 参数' },
    { key: '请求体', label: '请求体', placeholder: 'JSON 请求体' },
    { key: '预期状态码', label: '预期状态码', placeholder: '200' },
    { key: '预期响应体', label: '预期响应体', placeholder: '' },
    { key: '断言规则', label: '断言规则', placeholder: '每行一条，如 json:$.code = 0；数据库检查点 db:SELECT count(*) FROM t = 1' },
    { key: '幂等性校验', label: '幂等性校验', placeholder: '' },
    { key: '备注', label: '备注', placeholder: '' },
  ],
  boundary: [
    { key: '边界类型', label: '边界类型', placeholder: '如：等价类边界' },
    { key: '边界描述', label: '边界描述', placeholder: '' },
    { key: '测试数据', label: '测试数据', placeholder: '' },
    { key: '备注', label: '备注', placeholder: '' },
  ],
  security: [
    { key: '权限类型', label: '权限类型', placeholder: '如：越权访问' },
    { key: '测试数据', label: '测试数据', placeholder: '' },
    { key: '备注', label: '备注', placeholder: '' },
  ],
  ui: [
    { key: '测试数据', label: '测试数据', placeholder: '' },
    { key: '执行时间', label: '执行时间', placeholder: '' },
    { key: '备注', label: '备注', placeholder: '' },
  ],
  exception: [
    { key: '异常类型', label: '异常类型', placeholder: '如：网络超时' },
    { key: '测试数据', label: '测试数据', placeholder: '' },
    { key: '备注', label: '备注', placeholder: '' },
  ],
}

/** 列表列渲染用的功能点名称，跟随本页当前项目。 */
const extraQuery = useProjectExtraQuery()
const { moduleOptions, loadModuleOptions } = useProjectModuleOptions()
const { versionOptions, loadVersionOptions } = useProjectVersionOptions()

/**
 * 功能点筛选面板（原「用例树」独立页并入这里）。
 * 节点数字按「本级 + 下级」汇总，点一下写进 moduleId 筛选，与列表看到的结果一致。
 */
interface ModuleNavMeta {
  /** 写进 moduleId 筛选的值：功能点为子树 id 列表，未关联为 'none'，全部为空。 */
  query: string
  /** 本级 + 下级的用例数，与列表按该节点筛出来的条数同口径。 */
  total: number
}

/** 「全部用例」「未关联功能点」是前端合成的节点，接口里没有；负 id 占位避免和真实模块撞键。 */
const NAV_ALL_ID = -1
const NAV_NONE_ID = -2

const moduleNavRef = ref<ModuleTreeExpose | null>(null)
const moduleNavNodes = ref<CaseTreeNode[]>([])
const moduleNavMeta = ref<Map<string, ModuleNavMeta>>(new Map())
const moduleNavLoading = ref(false)
const moduleKeyword = ref('')
const caseTotal = ref(0)
/** 当前写进列表 moduleId 的筛选串：面板高亮与「再点一次取消」都以它为准。 */
const activeModuleQuery = ref('')
const hasModuleNodes = computed(() => moduleNavNodes.value.some((node) => Number(node.id) > 0))

function navCountOf(node: ModuleNode): number {
  return moduleNavMeta.value.get(String(node.id))?.total ?? 0
}

function navQueryOf(node: ModuleNode): string {
  return moduleNavMeta.value.get(String(node.id))?.query ?? String(node.id)
}

function syntheticNavNode(id: number, name: string, count: number): CaseTreeNode {
  return {
    id,
    projectId: appStore.currentProjectId ?? 0,
    parentId: null,
    nodeType: 'feature',
    name,
    code: '',
    description: '',
    sortOrder: 0,
    status: 'active',
    depth: 0,
    path: name,
    references: {},
    cases: [],
    caseCount: count,
    passCount: 0,
    failCount: 0,
    children: [],
  }
}

/**
 * 一次递归把「子树 id 串 + 子树用例数」登记进 meta。
 * 节点数字、moduleId 筛选、用例续取三个口径都来自这里，面板和列表才对得上。
 */
function collectNavMeta(
  list: CaseTreeNode[],
  meta: Map<string, ModuleNavMeta>,
): { ids: string[]; total: number } {
  const ids: string[] = []
  let total = 0
  list.forEach((node) => {
    const child = collectNavMeta((node.children ?? []) as CaseTreeNode[], meta)
    const own = [String(node.id), ...child.ids]
    const count = Number(node.caseCount ?? 0) + child.total
    meta.set(String(node.id), { query: own.join(','), total: count })
    ids.push(...own)
    total += count
  })
  return { ids, total }
}

/** 节点用例续取：筛选口径与「点这个节点筛列表」完全一致，一页 100 条（后端 MAX_PAGE_SIZE）。 */
function loadNodeCases(node: ModuleNode, pageNum: number): Promise<PagePayload<TestCase>> {
  const query = navQueryOf(node)
  return caseApi.list({
    projectId: appStore.currentProjectId ?? undefined,
    versionId: Number(route.query.versionId) || undefined,
    moduleId: query || undefined,
    pageNum,
    pageSize: NODE_CASE_PAGE_SIZE,
  })
}

async function loadModuleNav(): Promise<void> {
  const pid = appStore.currentProjectId
  if (!pid) {
    moduleNavNodes.value = []
    moduleNavMeta.value = new Map()
    caseTotal.value = 0
    moduleNavRef.value?.resetDrilldown()
    return
  }
  moduleNavLoading.value = true
  try {
    // 节点数字跟着版本筛选走，否则和列表里的条数对不上
    const versionId = Number(route.query.versionId) || null
    const data = await caseApi.tree(pid, versionId)
    const meta = new Map<string, ModuleNavMeta>()
    collectNavMeta((data.list ?? []) as CaseTreeNode[], meta)
    // orphans 只是单批回传（后端默认 200 条一批），条数要以 orphanCount 为准
    const orphanCount = Number(data.orphanCount ?? (data.orphans ?? []).length)
    const total = Number(data.total ?? 0)
    meta.set(String(NAV_ALL_ID), { query: '', total })
    meta.set(String(NAV_NONE_ID), { query: 'none', total: orphanCount })
    const nodes: CaseTreeNode[] = [syntheticNavNode(NAV_ALL_ID, '全部用例', total), ...((data.list ?? []) as CaseTreeNode[])]
    if (orphanCount > 0) {
      nodes.push(syntheticNavNode(NAV_NONE_ID, '未关联测试点', orphanCount))
    }
    moduleNavMeta.value = meta
    moduleNavNodes.value = nodes
    caseTotal.value = total
    await nextTick()
    syncModuleNav()
    // 新建 / 删除 / 导入后重拉树：旧缓存的页码不再可信，展开着的节点重取第一页
    moduleNavRef.value?.invalidateCases()
  } catch (err) {
    moduleNavNodes.value = []
    moduleNavMeta.value = new Map()
    caseTotal.value = 0
    ElMessage.error(err instanceof Error ? err.message : '测试点加载失败')
  } finally {
    moduleNavLoading.value = false
  }
}

watch(
  () => route.query.versionId,
  () => {
    // 版本切换后旧的智能选测结果已不属于当前范围，先退出本地筛选
    if (riskFilterIds.value.length) {
      riskFilterIds.value = []
      tableRef.value?.reload()
    }
    void loadModuleNav()
    if (viewMode.value === 'mindmap') {
      void loadMindmapCases()
    }
  },
)

/** 地址栏或重置按钮改了筛选，面板高亮要跟着走，否则树和列表两边显示对不上。 */
function syncModuleNav(): void {
  activeModuleQuery.value = String(tableRef.value?.filterQuery().moduleId ?? '')
}

function clearModuleNav(): void {
  activeModuleQuery.value = ''
}

function onModuleNodeClick(node: ModuleNode): void {
  const query = navQueryOf(node)
  const deselect = query !== '' && query === activeModuleQuery.value
  const next = deselect ? '' : query
  activeModuleQuery.value = next
  tableRef.value?.setFilter('moduleId', next || undefined)
}

/** 面板里的用例行：点标题直接进详情，和列表行点击同一条路径。 */
function openCaseDetail(item: TestCase): void {
  void router.push(`/test-cases/${item.id}`)
}

const columns: ColumnDef[] = [
  { prop: 'caseNo', label: '编号', width: 100, sortable: true, sortProp: 'case_no' },
  { prop: 'title', label: '标题', minWidth: 220, sortable: true, sortProp: 'title' },
  { prop: 'caseType', label: '类型', width: 100, slot: 'caseType' },
  { prop: 'priority', label: '优先级', width: 90, slot: 'priority', sortable: true, sortProp: 'priority' },
  { prop: 'status', label: '执行状态', width: 100, slot: 'status', sortable: true, sortProp: 'status' },
  { prop: 'moduleId', label: '测试点', minWidth: 160, slot: 'moduleId' },
  { prop: 'versionCode', label: '版本号', width: 110 },
  { prop: 'versionName', label: '版本名称', width: 120 },
  { prop: 'id', label: '操作', width: 210, slot: 'actions' },
]

const searchFields = computed<SearchField[]>(() => [
  { prop: 'keyword', label: '标题 / 编号' },
  { prop: 'caseType', label: '类型', type: 'select', options: caseTypeOptions },
  { prop: 'priority', label: '优先级', type: 'select', options: CASE_PRIORITY_OPTIONS.map((p) => ({ label: p.label, value: p.value })) },
  { prop: 'status', label: '执行状态', type: 'select', options: caseStatusOptions },
  { prop: 'versionId', label: '版本', type: 'select', options: versionOptions.value },
  // 功能点由左侧面板驱动，不占工具栏；登记成筛选项才能进地址栏、被重置清掉、跟着导出走。
  { prop: 'moduleId', label: '测试点', hidden: true },
])

/** 智能选测结果作为本地展示筛选：有值时不再走服务端分页，只展示选中的用例。 */
const riskFilterIds = ref<number[]>([])

async function fetcher(query: Record<string, unknown>) {
  if (riskFilterIds.value.length) {
    // 选测结果来自本地筛选，单条用例被删掉时不影响其余行展示
    const results = await Promise.all(
      riskFilterIds.value.map((id) => caseApi.get(id).catch(() => null)),
    )
    const list = results.filter((item): item is TestCase => item !== null)
    return { list, pageNum: 1, pageSize: list.length || 1, total: list.length, pages: 1 }
  }
  return caseApi.list(query)
}

function caseTypeLabel(value: string): string {
  return caseTypeText(value)
}

function statusLabel(value: string): string {
  return caseStatusOptions.find((item) => item.value === value)?.label ?? value
}

function priorityTag(priority: string): 'danger' | 'warning' | 'info' | 'primary' {
  if (priority === 'P0') {
    return 'danger'
  }
  if (priority === 'P1') {
    return 'warning'
  }
  if (priority === 'P2') {
    return 'info'
  }
  return 'primary'
}

function statusTag(value: string): 'success' | 'danger' | 'warning' | 'info' {
  if (value === 'pass') {
    return 'success'
  }
  if (value === 'fail') {
    return 'danger'
  }
  if (value === 'blocked') {
    return 'warning'
  }
  return 'info'
}

function moduleName(id: number | null): string {
  if (!id) {
    return '-'
  }
  return moduleOptions.value.find((item) => item.id === id)?.name ?? String(id)
}

const dialogVisible = ref(false)
const saving = ref(false)
const editing = ref<TestCase | null>(null)
const form = reactive({
  title: '',
  projectId: null as number | null,
  moduleId: null as number | null,
  requirementId: null as number | null,
  versionId: null as number | null,
  caseType: 'functional',
  priority: 'P2',
  preconditions: '',
  stepsText: '',
  expectedText: '',
  tags: '',
  extra: {} as Record<string, string>,
})

const extraFields = computed<ExtraField[]>(() => EXTRA_FIELDS[form.caseType] ?? [])

const stepLineCount = computed(() => form.stepsText.split('\n').filter((l) => l.trim()).length)
const expectedLineCount = computed(() => form.expectedText.split('\n').filter((l) => l.trim()).length)
const pairMismatch = computed(() =>
  stepLineCount.value > 0 && expectedLineCount.value > 0 && stepLineCount.value !== expectedLineCount.value)

const previewLoading = ref(false)
const testDataPreview = ref<TestDataPreview | null>(null)
const testDataPreviewLabel = computed(() => {
  const p = testDataPreview.value
  if (!p) return ''
  if (p.kind === 'empty') return '空数据'
  const labels: Record<string, string> = {
    excel: 'Excel', json: 'JSON', 'inline-json': 'JSON', sql: 'SQL', txt: '文本', 'inline-text': '文本',
  }
  const base = labels[p.kind] ?? p.kind
  return p.rowCount > 0 ? `${base} · ${p.rowCount} 条记录` : `${base} · 文本`
})

async function previewTestData(): Promise<void> {
  previewLoading.value = true
  try {
    testDataPreview.value = await caseApi.previewTestData(
      form.extra['测试数据'] ?? '',
      form.projectId ?? appStore.currentProjectId,
    )
  } catch (err) {
    testDataPreview.value = null
    ElMessage.error(err instanceof Error ? err.message : '测试数据解析失败')
  } finally {
    previewLoading.value = false
  }
}

/** 表单里的版本、功能点、需求下拉跟随表单中选的项目，切换项目时重新拉取该项目的清单。 */
const formVersionOptions = ref<Array<{ label: string; value: number }>>([])
const formModuleOptions = ref<ModuleOption[]>([])
const formRequirementOptions = ref<Requirement[]>([])
const formModuleLoading = ref(false)
/** 请求回来时项目可能已经换过一次，只认最后一次请求的项目。 */
const formScopeProjectId = ref<number | null>(null)

async function loadFormOptions(pid: number | null): Promise<void> {
  formScopeProjectId.value = pid ?? null
  if (!pid) {
    formVersionOptions.value = []
    formModuleOptions.value = []
    formRequirementOptions.value = []
    return
  }
  const isStale = () => formScopeProjectId.value !== pid
  formModuleLoading.value = true
  try {
    try {
      const result = await projectVersionApi.list(pid)
      if (!isStale()) {
        formVersionOptions.value = result.list.map((v) => ({
          label: v.versionCode,
          value: v.id as number,
        }))
      }
    } catch {
      if (!isStale()) {
        formVersionOptions.value = []
      }
    }
    try {
      const modules = await moduleApi.options(pid, true)
      if (!isStale()) {
        formModuleOptions.value = modules
      }
    } catch {
      if (!isStale()) {
        formModuleOptions.value = []
      }
    }
    try {
      const page = await requirementApi.list({ projectId: pid, pageSize: 100 })
      if (!isStale()) {
        formRequirementOptions.value = page.list
      }
    } catch {
      if (!isStale()) {
        formRequirementOptions.value = []
      }
    }
  } finally {
    formModuleLoading.value = false
  }
}

watch(() => form.projectId, (pid) => void loadFormOptions(pid), { immediate: true })

// keep-alive 缓存下返回本页不会重新挂载：别处新增的版本/功能点/需求要靠激活时重拉
let formOptionsActivated = false
onActivated(() => {
  if (!formOptionsActivated) {
    formOptionsActivated = true
    return
  }
  void loadFormOptions(form.projectId ?? null)
})

/** 表单里换了项目，版本、功能点、需求都会指向别的项目，必须一起清掉。 */
function onProjectChange(): void {
  form.versionId = null
  form.moduleId = null
  form.requirementId = null
}

function openCreate(): void {
  editing.value = null
  const fq = tableRef.value?.filterQuery() ?? {}
  const moduleFilter = Number(fq.moduleId)
  Object.assign(form, {
    title: '',
    projectId: appStore.currentProjectId,
    // 列表正按单个功能点筛选时，新建的用例直接挂到该功能点下，保存后不会从列表里消失。
    moduleId: Number.isInteger(moduleFilter) && moduleFilter > 0 ? moduleFilter : null,
    requirementId: null,
    // 列表正按版本筛选时，新建的用例直接挂到该版本下，保存后不会从列表里消失。
    versionId: fq.versionId ? Number(fq.versionId) : null,
    caseType: 'functional',
    priority: 'P2',
    preconditions: '',
    stepsText: '',
    expectedText: '',
    tags: '',
    extra: {},
  })
  testDataPreview.value = null
  dialogVisible.value = true
}

async function openEdit(row: TestCase): Promise<void> {
  try {
    const detail = await caseApi.get(row.id)
    editing.value = detail
    Object.assign(form, {
      title: detail.title ?? '',
      projectId: detail.projectId ?? null,
      moduleId: detail.moduleId ?? null,
      requirementId: detail.requirementId ?? null,
      versionId: detail.versionId ?? null,
      caseType: detail.caseType ?? 'functional',
      priority: detail.priority ?? 'P2',
      preconditions: detail.preconditions ?? '',
      stepsText: (detail.steps ?? []).map((s) => s.action ?? '').join('\n'),
      expectedText: (detail.steps ?? []).some((s) => (s.expected ?? '').trim())
        ? (detail.steps ?? []).map((s) => s.expected ?? '').join('\n')
        : (detail.expectedResult ?? ''),
      tags: detail.tags ?? '',
      extra: { ...(detail.extra ?? {}) },
    })
    testDataPreview.value = null
    dialogVisible.value = true
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载用例失败')
  }
}

async function save(): Promise<void> {
  if (!form.title.trim()) {
    ElMessage.warning('标题为必填项')
    return
  }
  if (!form.projectId) {
    ElMessage.warning('请先选择项目')
    return
  }
  try {
    const existing = await caseApi.list({
      projectId: form.projectId,
      keyword: form.title.trim(),
      pageNum: 1,
      pageSize: 100,
    })
    const duplicated = (existing.list ?? []).find(
      (item) => item.title.trim() === form.title.trim() && item.id !== editing.value?.id,
    )
    if (duplicated) {
      await ElMessageBox.confirm(
        `已存在同名用例「${duplicated.caseNo} ${duplicated.title}」，还要继续保存吗？`,
        '疑似重复用例',
        { type: 'warning', confirmButtonText: '仍然保存', cancelButtonText: '返回修改' },
      )
    }
  } catch (err) {
    if (err !== 'cancel' && err !== 'close') {
      ElMessage.error(err instanceof Error ? err.message : '检查重复用例失败')
    }
    return
  }
  saving.value = true
  try {
    const trimTail = (lines: string[]): string[] => {
      const out = lines.map((line) => line.trim())
      while (out.length && !out[out.length - 1]) out.pop()
      return out
    }
    const stepLines = trimTail(form.stepsText.split('\n'))
    const expectedLines = trimTail(form.expectedText.split('\n'))
    const steps: CaseStep[] = []
    for (let i = 0; i < Math.max(stepLines.length, expectedLines.length); i++) {
      const action = stepLines[i] ?? ''
      const expected = expectedLines[i] ?? ''
      if (action || expected) steps.push({ action, expected })
    }
    const payload = {
      ...form,
      steps,
      expectedResult: form.expectedText,
    }
    if (editing.value) {
      await caseApi.update(editing.value.id, payload)
    } else {
      await caseApi.create(payload)
    }
    ElMessage.success('保存成功')
    dialogVisible.value = false
    tableRef.value?.reload()
    void loadModuleNav()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    saving.value = false
  }
}

async function remove(row: TestCase): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `确认删除用例「${row.title}」？删除为软删，仍会占用编号；历史测试轮次的执行快照、结果和证据仍会保留，但当前用例列表不再显示该用例。`,
      '删除确认',
      { type: 'warning' },
    )
  } catch {
    return
  }
  try {
    await caseApi.remove(row.id)
    ElMessage.success('已删除')
    tableRef.value?.reload()
    void loadModuleNav()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '删除失败')
  }
}

function onRowClick(row: TestCase): void {
  void router.push(`/test-cases/${row.id}`)
}

const batchRemoving = ref(false)
const batchKnowledge = ref(false)

const runDialogVisible = ref(false)
const runLaunching = ref(false)
const runCaseIds = ref<number[]>([])
const roundMeta = ref<RoundMeta>({ types: [], presets: [], templates: [] })
const runEnvs = ref<TestEnv[]>([])
const runForm = reactive({
  name: '',
  roundType: '',
  goal: '',
  versionId: null as number | null,
  envId: null as number | null,
  plannedRange: null as [string, string] | null,
})

const runEnvIsProd = computed(
  () => runEnvs.value.find((item) => item.id === runForm.envId)?.kind === 'prod',
)

function defaultRunName(): string {
  const now = new Date()
  const pad = (value: number) => String(value).padStart(2, '0')
  return `用例批量验证 · ${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())} ${pad(now.getHours())}:${pad(now.getMinutes())}`
}

async function openRunDialog(rows: Record<string, any>[]): Promise<void> {
  const ids = rows.map((row) => Number(row.id)).filter((id) => Number.isInteger(id) && id > 0)
  if (!ids.length) {
    ElMessage.warning('请先勾选要执行的用例')
    return
  }
  runCaseIds.value = ids
  runForm.name = defaultRunName()
  runForm.roundType = ''
  runForm.goal = ''
  runForm.versionId = null
  runForm.envId = null
  runForm.plannedRange = null
  runDialogVisible.value = true
  if (!roundMeta.value.types.length) {
    try {
      roundMeta.value = await testRunApi.roundMeta()
    } catch {
      // 元数据不可用时仍允许发起，只是不带轮次类型
    }
  }
  if (!runEnvs.value.length) {
    try {
      runEnvs.value = (await testEnvApi.list()).list
    } catch {
      runEnvs.value = []
    }
  }
}

function onRunRoundTypeChange(value: string): void {
  const hit = roundMeta.value.types.find((item) => item.value === value)
  runForm.goal = hit?.goal ?? ''
}

async function launchRun(): Promise<void> {
  if (!runForm.name.trim()) {
    ElMessage.warning('轮次名称不能为空')
    return
  }
  if (!runCaseIds.value.length) {
    ElMessage.warning('请先勾选要执行的用例')
    return
  }
  const prodEnv = runEnvs.value.find((item) => item.id === runForm.envId)
  if (prodEnv?.kind === 'prod') {
    try {
      await ElMessageBox.confirm(
        `即将在「${prodEnv.name}」生产环境发起轮次，确认继续？`,
        '生产环境确认',
        { type: 'warning' },
      )
    } catch {
      return
    }
  }
  runLaunching.value = true
  try {
    const run = await testRunApi.create({
      projectId: appStore.currentProjectId,
      name: runForm.name.trim(),
      caseIds: runCaseIds.value,
      roundType: runForm.roundType || undefined,
      goal: runForm.goal || undefined,
      versionId: runForm.versionId ?? undefined,
      envId: runForm.envId ?? undefined,
      plannedStart: runForm.plannedRange?.[0] || undefined,
      plannedEnd: runForm.plannedRange?.[1] || undefined,
    })
    ElMessage.success(`已发起轮次「${run.name}」，共 ${run.total} 条用例`)
    runDialogVisible.value = false
    tableRef.value?.clearSelection()
    void router.push({ name: 'test-run-detail', params: { id: run.id } })
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '发起轮次失败')
  } finally {
    runLaunching.value = false
  }
}

async function batchAddKnowledge(rows: Record<string, any>[]): Promise<void> {
  if (!rows.length || !appStore.currentProjectId) return
  batchKnowledge.value = true
  let done = 0
  let failed = 0
  try {
    for (const row of rows) {
      const steps = (row.steps ?? []).map((step: any) => `${step.action ?? ''}${step.expected ? ` → ${step.expected}` : ''}`)
      try {
        await knowledgeApi.createDraft({
          projectId: appStore.currentProjectId,
          title: `${row.caseNo} ${row.title}`,
          content: [`用例：${row.caseNo} ${row.title}`, `优先级：${row.priority ?? '-'}`, `预期结果：${row.expectedResult || '-'}`, ...steps].join('\n'),
          summary: row.title,
          category: '踩坑记录',
          sourceType: 'case_asset',
          refType: 'test_case',
          refId: row.id,
          refLabel: row.title,
          producer: 'case_batch',
        })
        done += 1
      } catch {
        failed += 1
      }
    }
    if (done) ElMessage.success(`已提交 ${done} 条用例到知识待审池`)
    if (failed) ElMessage.warning(`${failed} 条提交失败，请检查后重试`)
    tableRef.value?.clearSelection()
  } finally {
    batchKnowledge.value = false
  }
}

async function batchRemove(rows: Record<string, any>[]): Promise<void> {
  const ids = rows.map((row) => Number(row.id)).filter((id) => Number.isInteger(id) && id > 0)
  if (!ids.length) {
    return
  }
  try {
    await ElMessageBox.confirm(
      `确认删除选中的 ${ids.length} 条用例？删除为软删，仍会占用编号；历史测试轮次的执行快照、结果和证据仍会保留，但当前用例列表不再显示这些用例。`,
      '批量删除确认',
      { type: 'warning' },
    )
  } catch {
    return
  }
  batchRemoving.value = true
  try {
    const result = await caseApi.batchRemove(ids)
    const skipped = result.skipped?.length ? `，跳过 ${result.skipped.length} 条` : ''
    ElMessage.success(`已删除 ${result.count} 条${skipped}`)
    tableRef.value?.clearSelection()
    tableRef.value?.reload()
    void loadModuleNav()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '批量删除失败')
  } finally {
    batchRemoving.value = false
  }
}

const importVisible = ref(false)
const importing = ref(false)
const importPreviewing = ref(false)
const importPreview = ref<CaseImportPreview | null>(null)
const fileList = ref<UploadFiles>([])
let pickedFile: UploadFile | null = null

/** 每次打开都从干净状态开始，避免上一份文件的预览混进来。 */
function openImport(): void {
  fileList.value = []
  pickedFile = null
  importPreview.value = null
  importVisible.value = true
}

/** 统一拼装导入表单：dryRun=true 只预览，false 才真正落库。 */
function buildImportForm(dryRun: boolean): FormData | null {
  if (!pickedFile?.raw) {
    ElMessage.warning('请先选择用例文件')
    return null
  }
  if (!appStore.currentProjectId) {
    ElMessage.warning('请先在本页「项目」下拉选择项目')
    return null
  }
  const data = new FormData()
  data.append('file', pickedFile.raw)
  data.append('projectId', String(appStore.currentProjectId))
  data.append('dryRun', dryRun ? 'true' : 'false')
  return data
}

async function previewImport(): Promise<void> {
  importPreview.value = null
  const data = buildImportForm(true)
  if (!data) return
  importPreviewing.value = true
  try {
    const result = await caseApi.importExcel(data)
    if ('dryRun' in result && result.dryRun) {
      importPreview.value = result
    } else {
      ElMessage.warning('预览返回格式异常，请重试')
    }
  } catch (err) {
    importPreview.value = null
    ElMessage.error(err instanceof Error ? err.message : '解析文件失败')
  } finally {
    importPreviewing.value = false
  }
}

function onFileChange(file: UploadFile, files: UploadFiles): void {
  pickedFile = file
  fileList.value = files.slice(-1)
  void previewImport()
}

function onFileRemove(): void {
  pickedFile = null
  fileList.value = []
  importPreview.value = null
}

function closeImport(): void {
  importVisible.value = false
  fileList.value = []
  pickedFile = null
  importPreview.value = null
}

function importActionLabel(action: string): string {
  return { create: '新增', skip: '跳过', failed: '失败' }[action] ?? action
}

function importActionTag(action: string): 'success' | 'warning' | 'danger' | 'info' {
  if (action === 'create') return 'success'
  if (action === 'skip') return 'warning'
  if (action === 'failed') return 'danger'
  return 'info'
}

async function doImport(): Promise<void> {
  if (!importPreview.value) {
    ElMessage.warning('请先选择文件完成预览')
    return
  }
  const data = buildImportForm(false)
  if (!data) return
  importing.value = true
  try {
    const result = await caseApi.importExcel(data)
    if ('dryRun' in result) {
      ElMessage.warning('服务端仍返回预览结果，未写入用例，请重试')
      return
    }
    const renumbered = result.renumbered ?? 0
    ElMessage.success(
      `导入完成：新增 ${result.created ?? 0} 条，跳过 ${result.skipped ?? 0} 条` +
        (result.failed ? `，失败 ${result.failed} 条` : '') +
        (renumbered ? `，${renumbered} 条编号冲突已自动重排` : ''),
    )
    closeImport()
    tableRef.value?.reload()
    void loadModuleNav()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '导入失败')
  } finally {
    importing.value = false
  }
}

function exportGuard(): string {
  return appStore.currentProjectId ? '' : '请先在本页「项目」下拉选择项目'
}

function resolveExportUrl(format: string): string {
  return caseApi.exportUrl({
    projectId: appStore.currentProjectId,
    format,
    ...tableRef.value?.filterQuery(),
  })
}

const coverageVisible = ref(false)
const coverageLoading = ref(false)
const coverageRows = ref<ModuleCoverage[]>([])
const coverageUnassigned = ref<ModuleCoverageStat | null>(null)
const coverageTotal = ref(0)

/** 未关联功能点的用例单独占一行，保证和当前范围的用例总数对得上。 */
const coverageTableRows = computed<ModuleCoverage[]>(() => {
  const left = coverageUnassigned.value
  if (!left || left.caseCount === 0) {
    return coverageRows.value
  }
  return [
    ...coverageRows.value,
    {
      moduleId: 0,
      name: '未关联测试点',
      nodeType: 'module',
      parentId: null,
      path: '未关联测试点',
      ...left,
    },
  ]
})

const coverageSummary = computed(() => {
  const left = coverageUnassigned.value?.caseCount ?? 0
  return `当前范围共 ${coverageTotal.value} 条用例，其中未关联测试点 ${left} 条。`
    + '数字按「本级 + 下级」统计，与左侧测试点面板一致。'
})

function coverageRowClass({ row }: { row: ModuleCoverage }): string {
  return row.moduleId === 0 ? 'coverage-table__row--unassigned' : ''
}

async function loadCoverage(): Promise<void> {
  const projectId = appStore.currentProjectId
  if (!projectId) {
    coverageRows.value = []
    coverageUnassigned.value = null
    coverageTotal.value = 0
    return
  }
  coverageLoading.value = true
  try {
    // 矩阵跟着当前列表的版本筛选走，否则和列表里的条数对不上
    const versionId = Number(tableRef.value?.filterQuery().versionId) || null
    const result = await caseApi.coverageModules(projectId, versionId)
    const rows = result.list ?? []
    const unassigned = result.unassigned ?? null
    coverageRows.value = rows
    coverageUnassigned.value = unassigned
    // 根节点之间不重叠；根之和 + 未关联 = 当前范围用例总数
    coverageTotal.value =
      rows.filter((row) => row.parentId === null).reduce((sum, row) => sum + row.caseCount, 0)
      + (unassigned?.caseCount ?? 0)
  } catch (err) {
    coverageRows.value = []
    coverageUnassigned.value = null
    coverageTotal.value = 0
    ElMessage.error(err instanceof Error ? err.message : '加载覆盖矩阵失败')
  } finally {
    coverageLoading.value = false
  }
}

function openCoverage(): void {
  coverageVisible.value = true
  void loadCoverage()
}

// ---- V2.6.0：用例质量体检 ----
const qualityVisible = ref(false)
const qualityLoading = ref(false)
const quality = ref<CaseQualityResult | null>(null)
const qualitySeverity = ref<'' | 'high' | 'medium' | 'low'>('')

const filteredQualityIssues = computed<CaseQualityIssue[]>(() => {
  const issues = quality.value?.issues ?? []
  if (!qualitySeverity.value) return issues
  return issues.filter((item) => item.severity === qualitySeverity.value)
})

function qualityGradeTag(grade: string): 'success' | 'primary' | 'warning' | 'danger' {
  if (grade === 'A') return 'success'
  if (grade === 'B') return 'primary'
  if (grade === 'C') return 'warning'
  return 'danger'
}

function severityTag(severity: string): 'danger' | 'warning' | 'info' {
  if (severity === 'high') return 'danger'
  if (severity === 'medium') return 'warning'
  return 'info'
}

function openQualityIssue(row: CaseQualityIssue): void {
  openCaseDetailById(row.caseId)
}

async function loadQuality(): Promise<void> {
  const projectId = appStore.currentProjectId
  if (!projectId) {
    ElMessage.warning('请先在本页「项目」下拉选择项目')
    return
  }
  const filter = tableRef.value?.filterQuery() ?? {}
  const moduleText = String(filter.moduleId ?? '')
  qualityLoading.value = true
  try {
    quality.value = await caseApi.quality({
      projectId,
      // 左侧面板的 moduleId 可能是子树 id 串，只有单个数字才符合接口参数
      moduleId: /^\d+$/.test(moduleText) ? Number(moduleText) : undefined,
      versionId: Number(filter.versionId) || undefined,
    })
  } catch (err) {
    quality.value = null
    ElMessage.error(err instanceof Error ? err.message : '质量体检失败')
  } finally {
    qualityLoading.value = false
  }
}

function openQuality(): void {
  if (!appStore.currentProjectId) {
    ElMessage.warning('请先在本页「项目」下拉选择项目')
    return
  }
  qualityVisible.value = true
  qualitySeverity.value = ''
  void loadQuality()
}

// ---- V2.6.0：AI 局部修订 ----
const patchDialogVisible = ref(false)
const patchCaseIds = ref<number[]>([])
const patchInstruction = ref('')
const patchAttachmentIds = ref<string[]>([])
const patchAttachmentRef = ref<InstanceType<typeof AiAttachmentInput> | null>(null)
const patchGenerating = ref(false)
const patchDetailVisible = ref(false)
const patchLoading = ref(false)
const patchActing = ref<number | null>(null)
const patchDetail = ref<CasePatchDetail | null>(null)

function patchStatusTag(status: string): 'success' | 'warning' | 'danger' | 'info' | 'primary' {
  if (status === 'applied') return 'success'
  if (status === 'dismissed') return 'info'
  if (status === 'partial') return 'warning'
  if (status === 'pending') return 'primary'
  return 'info'
}

function openPatch(): void {
  const rows = tableRef.value?.selectedRows() ?? []
  const ids = rows
    .map((row) => Number(row.id))
    .filter((id) => Number.isInteger(id) && id > 0)
  if (!ids.length) {
    ElMessage.warning('请勾选列表最左侧的复选框来选择用例，可多选；横向滚动后复选框仍会固定在左侧')
    return
  }
  patchCaseIds.value = ids
  patchInstruction.value = ''
  patchAttachmentIds.value = []
  patchAttachmentRef.value?.reset()
  patchDialogVisible.value = true
}

/** 关闭修订弹窗后删除参考附件，避免残留文件。 */
function onPatchClosed(): void {
  if (patchGenerating.value) return
  void patchAttachmentRef.value?.dispose()
}

async function submitPatch(): Promise<void> {
  const projectId = appStore.currentProjectId
  if (!projectId) {
    ElMessage.warning('请先在本页「项目」下拉选择项目')
    return
  }
  if (!patchInstruction.value.trim() && !patchAttachmentIds.value.length) {
    ElMessage.warning('请填写修订指令或上传参考附件')
    return
  }
  patchGenerating.value = true
  try {
    const result = await caseApi.generatePatch({
      projectId,
      caseIds: patchCaseIds.value,
      instruction: patchInstruction.value.trim() || '请根据所附附件修改这批用例',
      attachmentIds: patchAttachmentIds.value,
    })
    if ('generated' in result && result.generated === false) {
      ElMessage.warning(result.message || '暂无可用 AI 模型，未生成修订')
      patchDialogVisible.value = false
      return
    }
    patchDialogVisible.value = false
    patchDetail.value = result as CasePatchDetail
    patchDetailVisible.value = true
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '生成修订失败')
  } finally {
    patchGenerating.value = false
  }
}

function replacePatchItem(updated: CasePatchItem): void {
  const detail = patchDetail.value
  if (!detail) return
  const index = detail.items.findIndex((item) => item.id === updated.id)
  if (index >= 0) {
    detail.items.splice(index, 1, updated)
  }
  detail.counts = detail.items.reduce<Record<string, number>>((counts, item) => {
    counts[item.status] = (counts[item.status] ?? 0) + 1
    return counts
  }, { pending: 0, applied: 0, dismissed: 0 })
  detail.status = detail.counts.pending ? 'pending'
    : detail.counts.applied && detail.counts.dismissed ? 'partial'
      : detail.counts.applied ? 'applied' : 'dismissed'
  detail.statusLabel = patchStatusTagText(detail.status)
}

function patchStatusTagText(status: string): string {
  return { pending: '待审', applied: '已采纳', dismissed: '已忽略', partial: '部分处理' }[status] ?? status
}

async function adoptPatch(item: CasePatchItem): Promise<void> {
  const projectId = appStore.currentProjectId
  if (!projectId) return
  try {
    await ElMessageBox.confirm(
      `确认采纳「${item.caseNo} ${item.caseTitle}」的修订？将直接写回用例${item.targetLabel}。`,
      '采纳确认',
      { type: 'warning' },
    )
  } catch {
    return
  }
  patchActing.value = item.id
  try {
    const result = await caseApi.adoptPatchItem(item.id, projectId)
    replacePatchItem(result.item)
    ElMessage.success('已采纳并写回用例')
    tableRef.value?.reload()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '采纳失败')
  } finally {
    patchActing.value = null
  }
}

async function dismissPatch(item: CasePatchItem): Promise<void> {
  const projectId = appStore.currentProjectId
  if (!projectId) return
  patchActing.value = item.id
  try {
    const result = await caseApi.dismissPatchItem(item.id, projectId)
    replacePatchItem(result.item)
    ElMessage.success('已忽略该条修订')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '忽略失败')
  } finally {
    patchActing.value = null
  }
}

// ---- V2.6.0：风险驱动选测 ----
const riskDialogVisible = ref(false)
const riskScope = ref('')
const riskVersionId = ref<number | null>(null)
const riskResult = ref<RiskSelectionResult | null>(null)
const riskLoading = ref(false)
const riskSelectedIds = ref<number[]>([])
const riskTableRef = ref<TableInstance>()

function openRiskSelection(): void {
  riskDialogVisible.value = true
  riskScope.value = ''
  riskVersionId.value = Number(tableRef.value?.filterQuery().versionId) || null
  riskResult.value = null
  riskSelectedIds.value = []
}

async function loadRiskSelection(): Promise<void> {
  const projectId = appStore.currentProjectId
  if (!projectId) {
    ElMessage.warning('请先在本页「项目」下拉选择项目')
    return
  }
  if (!riskScope.value.trim()) {
    ElMessage.warning('请填写变更范围描述')
    return
  }
  riskLoading.value = true
  try {
    const result = await caseApi.riskSelection({
      projectId,
      versionId: riskVersionId.value ?? undefined,
      changeScope: riskScope.value.trim(),
      limit: 50,
    })
    riskResult.value = result
    riskSelectedIds.value = result.items.map((item) => item.caseId)
    await nextTick()
    riskTableRef.value?.clearSelection()
    riskTableRef.value?.toggleAllSelection()
  } catch (err) {
    riskResult.value = null
    riskSelectedIds.value = []
    ElMessage.error(err instanceof Error ? err.message : '智能选测失败')
  } finally {
    riskLoading.value = false
  }
}

function onRiskSelectionChange(rows: RiskSelectionItem[]): void {
  riskSelectedIds.value = rows.map((row) => row.caseId)
}

function applyRiskFilter(): void {
  const ids = riskSelectedIds.value.length
    ? [...riskSelectedIds.value]
    : (riskResult.value?.items ?? []).map((item) => item.caseId)
  if (!ids.length) {
    ElMessage.warning('请先勾选要展示的用例')
    return
  }
  riskFilterIds.value = ids
  riskDialogVisible.value = false
  tableRef.value?.clearSelection()
  tableRef.value?.reload()
  ElMessage.success(`已按智能选测结果筛选 ${ids.length} 条`)
}

function clearRiskFilter(): void {
  riskFilterIds.value = []
  tableRef.value?.reload()
}

useProjectScope({
  load: () => {
    void loadModuleOptions()
    void loadVersionOptions()
    void loadModuleNav()
    if (viewMode.value === 'mindmap') {
      void loadMindmapCases()
    }
  },
  resetScopedFilters: () => {
    clearModuleNav()
    // 旧项目的版本、功能点筛选在新项目里不存在，留着会把列表筛成空。
    tableRef.value?.clearFilter(['versionId', 'moduleId'])
    mindmapCases.value = []
    riskFilterIds.value = []
    riskResult.value = null
    quality.value = null
  },
})

watch(
  () => route.query.view,
  (value) => {
    const mode = value === 'mindmap' ? 'mindmap' : 'list'
    if (mode === viewMode.value) return
    viewMode.value = mode
    if (mode === 'mindmap') {
      void loadModuleNav()
      void loadMindmapCases()
    }
  },
)
</script>

<style scoped>
.case-page-header {
  flex-wrap: wrap;
  row-gap: 8px;
}

.case-page-header__main {
  justify-content: flex-end;
}

/* 操作栏：次要操作连续排列，主操作固定靠右，避免中间出现大段空白或换行错位 */
.case-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}

.case-actions__group {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.case-actions__primary {
  margin-left: auto;
}

.case-layout {
  display: grid;
  /* 功能点三级树（模块/子模块/功能）名称容易被截断看不清；加宽到 320~460px */
  grid-template-columns: minmax(320px, 460px) minmax(0, 1fr);
  gap: 12px;
  align-items: start;
}

/* 表格列宽之和超过剩余空间时靠自身横向滚动，不能把网格列撑破 */
.case-layout > .panel {
  min-width: 0;
}

.case-nav__title {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0 0 10px;
  font-size: 15px;
}

.case-nav__filter {
  margin-bottom: 8px;
}

.case-nav__hint {
  margin: 10px 0 0;
  font-size: 12px;
  line-height: 1.5;
}

@media (max-width: 1280px) {
  .case-layout {
    grid-template-columns: minmax(0, 1fr);
  }
}

.multiline-editor {
  width: 100%;
}

.multiline-editor__meta {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 4px;
  font-size: 12px;
}

.multiline-editor__warn {
  color: var(--el-color-warning);
}

.extra-row {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-bottom: 8px;
}

.extra-row--data {
  align-items: stretch;
}

.test-data-editor {
  flex: 1;
  min-width: 0;
}

.test-data-editor__bar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 6px;
}

.test-data-editor__hint {
  font-size: 12px;
}

.test-data-editor__sample {
  margin-top: 6px;
  padding: 6px 8px;
  background: var(--aitp-subtle);
  border: 1px solid var(--aitp-border);
  border-radius: 6px;
  font-size: 12px;
  max-height: 132px;
  overflow-y: auto;
}

.test-data-editor__row {
  white-space: pre-wrap;
  word-break: break-all;
}

.import-hint {
  font-size: 12px;
  margin: 10px 0 0;
}

.extra-editor {
  width: 100%;
}

.extra-label {
  width: 110px;
  flex: none;
  font-size: 12px;
  color: var(--aitp-text-secondary, #606266);
  padding-top: 6px;
}

.coverage-table {
  margin-top: 12px;
}

.coverage-table :deep(.coverage-table__row--unassigned) {
  color: var(--el-text-color-secondary);
  font-style: italic;
}

.risk-filter-hint {
  margin-bottom: 12px;
}

.quality-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
  margin-bottom: 12px;
}

.quality-score,
.quality-metric {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 8px 12px;
  border-radius: 8px;
  background: var(--el-fill-color-lighter);
  min-width: 74px;
}

.quality-score strong {
  font-size: 24px;
}

.quality-metric strong {
  font-size: 18px;
}

.quality-score span,
.quality-metric span {
  font-size: 12px;
  color: var(--aitp-text-weak);
}

.quality-metric.bad strong {
  color: var(--el-color-danger);
}

.quality-metric.warn strong {
  color: var(--el-color-warning);
}

.quality-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}

.quality-recommend {
  margin-top: 12px;
}

.patch-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 8px;
}

.patch-instruction {
  margin: 0 0 12px;
  font-size: 13px;
  color: var(--el-text-color-regular);
}

.patch-item {
  padding: 12px;
  margin-bottom: 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
}

.patch-item__head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.patch-item__title {
  font-weight: 600;
}

.patch-item__reason {
  margin: 8px 0;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.patch-diff {
  max-height: 220px;
  margin: 0;
  padding: 8px 10px;
  overflow: auto;
  border-radius: 6px;
  background: var(--el-fill-color-light);
  font-family: var(--aitp-font-mono, monospace);
  font-size: 12px;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-all;
}

.patch-item__actions {
  display: flex;
  gap: 8px;
  margin-top: 10px;
}

.risk-result {
  margin-top: 4px;
}

.risk-summary {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 10px;
  font-size: 13px;
}

.risk-case-title {
  margin-left: 8px;
}

.risk-reason {
  margin: 0 6px 4px 0;
}

.risk-hint {
  margin: 8px 0 0;
  font-size: 12px;
}

.import-preview {
  margin-top: 12px;
}

.import-preview__summary {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 8px;
  font-size: 13px;
}

.import-preview__ok {
  color: var(--el-color-success);
}

.import-preview__bad {
  color: var(--el-color-danger);
}
</style>

<style>
/* 用例编辑对话框：内容超高时可滚动到底，滚动条沿用主题色而非浏览器默认。
   用 :has 锁定含多行步骤编辑器的对话框，不依赖 Element Plus 的 custom-class（新版已忽略）。 */
.el-dialog:has(.multiline-editor) .el-dialog__body {
  max-height: calc(100vh - 220px);
  overflow-y: auto;
  padding-right: 14px;
  scrollbar-width: thin;
  scrollbar-color: var(--el-color-primary-light-5, #79bbff) var(--aitp-subtle, #f2f4f3);
}
.el-dialog:has(.multiline-editor) .el-dialog__body::-webkit-scrollbar {
  width: 8px;
}
.el-dialog:has(.multiline-editor) .el-dialog__body::-webkit-scrollbar-track {
  background: var(--aitp-subtle, #f2f4f3);
  border-radius: 4px;
}
.el-dialog:has(.multiline-editor) .el-dialog__body::-webkit-scrollbar-thumb {
  background: var(--el-color-primary-light-5, #79bbff);
  border-radius: 4px;
}
.el-dialog:has(.multiline-editor) .el-dialog__body::-webkit-scrollbar-thumb:hover {
  background: var(--el-color-primary-light-3, #a0cfff);
}
</style>
