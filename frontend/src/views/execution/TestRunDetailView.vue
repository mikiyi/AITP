<template>
  <div class="page">
    <DetailNotFound v-if="notFound" @back="goBack" @retry="load" />

    <div v-if="run" class="page-header">
      <div class="title-wrap">
        <el-button :icon="ArrowLeft" circle size="small" @click="goBack" />
        <h2 class="page-title">{{ run.name }}</h2>
        <el-tag size="small" :type="runStatusType(run.status)" effect="plain">
          {{ runStatusText(run.status) }}
        </el-tag>
        <el-tag v-if="run.versionCode" size="small" effect="plain">{{ run.versionCode }}</el-tag>
      </div>
      <div class="toolbar" style="margin: 0">
        <el-button :icon="Refresh" @click="refresh">刷新</el-button>
        <el-button :icon="Download" @click="exportResult">导出结果</el-button>
        <el-button :icon="Document" :loading="reporting" @click="generateRunReport">生成报告</el-button>
        <el-button :icon="DataAnalysis" @click="openEnvDiff">环境差异归因</el-button>
        <el-button
          type="primary"
          plain
          :icon="Cpu"
          :disabled="run.status === 'completed'"
          @click="openAutomation"
        >
          执行自动化
        </el-button>
        <el-button
          type="success"
          :icon="CircleCheck"
          :disabled="run.status === 'completed' || savingAll"
          :loading="completing"
          @click="complete"
        >
          完成轮次
        </el-button>
      </div>
    </div>

    <el-alert
      v-if="pendingTaskIds.length"
      type="info"
      :closable="false"
      show-icon
      class="task-queue-alert"
    >
      <template #title>
        已投递 {{ pendingTaskIds.length }} 个后台任务，正在自动刷新回写结果；
        <el-button link type="primary" @click="openTaskQueue">
          查看任务 {{ pendingTaskIds.map((id) => `#${id}`).join('、') }}
        </el-button>
      </template>
    </el-alert>

    <div v-if="run" class="panel panel-pad summary">
      <div class="summary-grid">
        <button
          type="button"
          class="summary-item summary-item--filter"
          :class="{ 'summary-item--active': !filterResult }"
          @click="filterResult = ''"
        >
          <span class="summary-label">用例总数</span>
          <strong>{{ run.total }}</strong>
        </button>
        <button
          type="button"
          class="summary-item summary-item--filter ok"
          :class="{ 'summary-item--active': filterResult === 'passed' }"
          @click="filterResult = 'passed'"
        >
          <span class="summary-label">通过</span>
          <strong>{{ run.passed }}</strong>
        </button>
        <button
          type="button"
          class="summary-item summary-item--filter bad"
          :class="{ 'summary-item--active': filterResult === 'failed' }"
          @click="filterResult = 'failed'"
        >
          <span class="summary-label">失败</span>
          <strong>{{ run.failed }}</strong>
        </button>
        <button
          type="button"
          class="summary-item summary-item--filter warn"
          :class="{ 'summary-item--active': filterResult === 'blocked' }"
          @click="filterResult = 'blocked'"
        >
          <span class="summary-label">阻塞</span>
          <strong>{{ run.blocked }}</strong>
        </button>
        <button
          type="button"
          class="summary-item summary-item--filter"
          :class="{ 'summary-item--active': filterResult === 'not_executed' }"
          @click="filterResult = 'not_executed'"
        >
          <span class="summary-label">未执行</span>
          <strong>{{ run.notExecuted }}</strong>
        </button>
        <button
          type="button"
          class="summary-item summary-item--filter warn"
          :class="{ 'summary-item--active': filterResult === 'pending' }"
          @click="filterResult = 'pending'"
        >
          <span class="summary-label">待处理</span>
          <strong>{{ pendingCount }}</strong>
        </button>
        <div class="summary-item">
          <span class="summary-label">通过率</span>
          <strong>{{ passRateText }}</strong>
        </div>
      </div>
      <el-progress
        :percentage="executedPercent"
        :stroke-width="8"
        :status="run.failed > 0 ? 'warning' : 'success'"
        :format="() => `已执行 ${run?.total ? run.total - run.notExecuted : 0}/${run?.total ?? 0}`"
      />
      <div class="summary-meta">
        <span>环境：{{ run.envName || run.env || '-' }}<template v-if="run.envKind">（{{ envKindText(run.envKind) }}）</template></span>
        <span>负责人：{{ run.owner || '-' }}</span>
        <span>开始：{{ dateTimeText(run.startedAt) }}</span>
        <span>完成：{{ dateTimeText(run.finishedAt) }}</span>
        <span v-if="run.planName">来自计划：{{ run.planName }}</span>
      </div>
    </div>

    <div v-if="run" class="panel panel-pad">
      <div class="toolbar">
        <el-select v-model="filterResult" placeholder="执行结果" clearable style="width: 140px">
          <el-option v-for="item in filterOptions" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
        <el-input
          v-model="keyword"
          placeholder="搜索用例编号 / 标题"
          clearable
          style="width: 220px"
        />
        <el-select v-model="batchResult" placeholder="批量设为" style="width: 130px">
          <el-option v-for="item in resultOptions" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
        <el-button :disabled="!selectedRows.length || !batchResult || run.status === 'completed'" @click="applyBatchResult">
          批量设为（仅本地，{{ selectedRows.length }}）
        </el-button>
        <el-button
          class="save-all"
          type="primary"
          :loading="savingAll"
          :disabled="!dirtyIds.length || run.status === 'completed'"
          @click="saveAll"
        >
          保存结果（{{ dirtyIds.length }}）
        </el-button>
        <el-button
          class="precheck-button"
          :icon="Finished"
          :loading="precheckLoading"
          @click="openPrecheck"
        >
          执行前自检
        </el-button>
        <el-button :icon="Aim" :disabled="run.status === 'completed'" @click="openRunRiskSelection">智能加测</el-button>
        <el-button
          type="primary"
          plain
          :icon="VideoPlay"
          :disabled="!interfaceCaseCount || run.status === 'completed'"
          @click="openInterface()"
        >
          批量执行接口用例（{{ interfaceCaseCount }}）
        </el-button>
      </div>

      <el-table
        ref="tableRef"
        :data="filteredCases"
        border
        stripe
        size="small"
        row-key="id"
        @selection-change="onSelectionChange"
      >
        <el-table-column type="selection" width="42" reserve-selection />
        <el-table-column prop="seq" label="#" width="48" align="center" />
        <el-table-column label="用例" min-width="220">
          <template #default="scope">
            <div class="case-title">
              <el-button link type="primary" @click="openCase(scope.row)">{{ scope.row.caseNo }}</el-button>
              <el-button link class="case-name" @click="openCase(scope.row)">{{ scope.row.title }}</el-button>
            </div>
            <div class="case-sub">
              <el-tag size="small" effect="plain">{{ scope.row.priority }}</el-tag>
              <span v-if="scope.row.module">{{ scope.row.module }}</span>
              <span v-if="scope.row.caseType === 'interface'" class="iface-hint">
                {{ interfaceHint(scope.row) }}
              </span>
              <span v-if="scope.row.preconditions">前置：{{ scope.row.preconditions }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="预期结果" min-width="160" show-overflow-tooltip>
          <template #default="scope">{{ scope.row.expectedResult || '-' }}</template>
        </el-table-column>
        <el-table-column label="结果" width="118">
          <template #default="scope">
            <el-select
              v-model="scope.row.result"
              size="small"
              :class="resultClass(scope.row.result)"
              :disabled="run.status === 'completed'"
              @change="markDirty(scope.row)"
            >
              <el-option v-for="item in resultOptions" :key="item.value" :label="item.label" :value="item.value" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="实际结果" min-width="170">
          <template #default="scope">
            <el-input
              v-model="scope.row.actualResult"
              size="small"
              type="textarea"
              :autosize="{ minRows: 1, maxRows: 3 }"
              placeholder="失败时填写实际现象"
              :disabled="run.status === 'completed'"
              @input="markDirty(scope.row)"
            />
          </template>
        </el-table-column>
        <el-table-column label="备注" min-width="120">
          <template #default="scope">
            <el-input
              v-model="scope.row.remark"
              size="small"
              placeholder="备注"
              :disabled="run.status === 'completed'"
              @input="markDirty(scope.row)"
            />
          </template>
        </el-table-column>
        <el-table-column label="缺陷" width="90">
          <template #default="scope">
            <el-button v-if="scope.row.bugId" link type="danger" @click="openBug(scope.row.bugId)">
              #{{ scope.row.bugId }}
            </el-button>
            <el-button
              v-else
              link
              type="warning"
              :disabled="scope.row.result !== 'failed'"
              @click="createBug(scope.row)"
            >
              提缺陷
            </el-button>
          </template>
        </el-table-column>
        <el-table-column label="执行人 / 时间" width="150">
          <template #default="scope">
            <div class="muted">{{ scope.row.executedBy || '-' }}</div>
            <div class="muted">{{ scope.row.executedAt ? dateTimeText(scope.row.executedAt) : '' }}</div>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="150" fixed="right">
          <template #default="scope">
            <el-button
              v-if="scope.row.caseType === 'interface'"
              link
              type="primary"
              :loading="interfaceRunning && interfaceTarget?.id === scope.row.id"
              :disabled="run.status === 'completed'"
              @click="openInterface(scope.row)"
            >
              执行接口
            </el-button>
            <el-button
              v-if="scope.row.result === 'failed' || scope.row.result === 'blocked'"
              link
              type="primary"
              @click="openEvidence(scope.row)"
            >证据</el-button>
            <el-button link type="danger" :disabled="run.status === 'completed'" @click="removeCase(scope.row)">移除</el-button>
          </template>
        </el-table-column>
        <template #empty>
          <span class="muted">轮次里还没有用例</span>
        </template>
      </el-table>
    </div>

    <div v-if="run" class="panel panel-pad">
      <AttachmentManager
        owner-type="test_run"
        :owner-id="run.id"
        title="轮次附件"
        hint="失败截图、执行日志、数据库快照、录屏等轮次级证据，随本轮次长期保留。"
      />
    </div>

    <div v-if="run && automationRuns.length" class="panel panel-pad auto-panel">
      <div class="auto-panel__head">
        <h3>自动化回写</h3>
        <span class="muted">脚本执行完成后按用例自动回写本轮结果</span>
      </div>
      <el-table :data="automationRuns" size="small" border max-height="260">
        <el-table-column label="脚本" min-width="200">
          <template #default="{ row }">
            <div class="auto-script">
              <span>{{ row.scriptName }}</span>
              <span class="muted text-mono">{{ row.scriptNo }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="runNo" label="执行编号" width="120" />
        <el-table-column label="脚本结果" width="100">
          <template #default="{ row }">
            <el-tag :type="autoRunTagType(row.status)" size="small" effect="plain">
              {{ autoRunStatusText(row.status) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="回写结论" width="130">
          <template #default="{ row }">
            <el-tooltip
              v-if="row.writebackStatus"
              :content="row.writebackSummary || '-'"
              placement="top"
            >
              <el-tag :type="writebackTagType(row.writebackStatus)" size="small" effect="plain">
                {{ row.writebackLabel || row.writebackStatus }}
              </el-tag>
            </el-tooltip>
            <span v-else class="muted">-</span>
          </template>
        </el-table-column>
        <el-table-column prop="writebackSummary" label="回写说明" min-width="240" show-overflow-tooltip />
        <el-table-column label="开始时间" width="170">
          <template #default="{ row }">{{ dateTimeText(row.startedAt) }}</template>
        </el-table-column>
      </el-table>
    </div>

    <el-drawer
      v-model="caseDetailVisible"
      title="用例执行详情"
      size="680px"
      :before-close="beforeCaseDetailClose"
      class="run-case-detail-drawer"
    >
      <template v-if="caseDetailTarget">
        <div class="run-case-detail__head">
          <div>
            <div class="run-case-detail__no">{{ caseDetailTarget.caseNo }}</div>
            <h3>{{ caseDetailTarget.title }}</h3>
          </div>
          <el-tag size="small" effect="plain">{{ caseDetailTarget.priority }}</el-tag>
        </div>
        <el-alert
          v-if="run?.status === 'completed'"
          title="轮次已完成，执行结果已冻结，当前仅可查看。"
          type="info"
          :closable="false"
          show-icon
          class="run-case-detail__notice"
        />
        <section class="run-case-detail__section">
          <h4>前置条件</h4>
          <p class="run-case-detail__text">{{ caseDetailTarget.preconditions || '无' }}</p>
        </section>
        <section class="run-case-detail__section">
          <h4>操作步骤与预期</h4>
          <el-table :data="caseDetailTarget.steps" size="small" border max-height="320">
            <el-table-column type="index" label="#" width="48" align="center" />
            <el-table-column prop="action" label="操作步骤" min-width="220" />
            <el-table-column prop="expected" label="预期结果" min-width="180" />
            <template #empty>
              <span class="muted">该用例没有分步描述</span>
            </template>
          </el-table>
          <div class="run-case-detail__expected">
            <span class="muted">整体预期：</span>{{ caseDetailTarget.expectedResult || '无' }}
          </div>
        </section>
        <section class="run-case-detail__section">
          <h4>手工执行记录</h4>
          <el-form label-width="90px">
            <el-form-item label="测试结果">
              <el-select
                v-model="caseExecutionForm.result"
                style="width: 100%"
                :disabled="run?.status === 'completed' || savingCaseResult"
              >
                <el-option v-for="item in resultOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
            <el-form-item label="实际结果">
              <el-input
                v-model="caseExecutionForm.actualResult"
                type="textarea"
                :rows="5"
                placeholder="按实际操作填写现象；失败或阻塞时建议写明复现步骤"
                :disabled="run?.status === 'completed' || savingCaseResult"
              />
            </el-form-item>
            <el-form-item label="备注">
              <el-input
                v-model="caseExecutionForm.remark"
                type="textarea"
                :rows="3"
                placeholder="可补充风险、证据说明或待跟进事项"
                :disabled="run?.status === 'completed' || savingCaseResult"
              />
            </el-form-item>
            <el-form-item label="执行人">
              <el-input
                v-model="caseExecutionForm.executedBy"
                maxlength="64"
                placeholder="默认 local"
                :disabled="run?.status === 'completed' || savingCaseResult"
              />
            </el-form-item>
          </el-form>
        </section>
      </template>
      <template #footer>
        <el-button
          v-if="caseDetailTarget?.caseType === 'interface'"
          :disabled="run?.status === 'completed'"
          @click="openInterface(caseDetailTarget)"
        >执行此接口</el-button>
        <el-button v-if="caseDetailTarget" link type="primary" @click="openCaseAsset(caseDetailTarget)">
          查看用例资产详情
        </el-button>
        <span class="run-case-detail__footer-spacer" />
        <el-button :disabled="savingCaseResult" @click="requestCaseDetailClose">取消</el-button>
        <el-button
          v-if="run?.status !== 'completed'"
          type="primary"
          :loading="savingCaseResult"
          @click="saveCaseResult"
        >保存执行结果</el-button>
      </template>
    </el-drawer>

    <el-dialog v-model="interfaceDialogVisible" title="执行接口用例" width="480px">
      <el-form label-width="90px">
        <el-form-item label="执行范围">
          <span v-if="interfaceTarget">{{ interfaceTarget.caseNo }} {{ interfaceTarget.title }}</span>
          <span v-else>全部 {{ interfaceCaseCount }} 条接口用例（投递任务队列逐条执行）</span>
        </el-form-item>
        <el-form-item label="执行环境">
          <el-select v-model="interfaceEnvId" placeholder="请选择测试环境" style="width: 100%">
            <el-option
              v-for="env in envOptions"
              :key="env.id"
              :label="`${env.name}（${env.kindLabel || env.kind}）`"
              :value="env.id"
            />
          </el-select>
          <div v-if="!envOptions.length" class="env-hint">
            还没有测试环境，请先到「执行与探索 → 执行环境 → 测试环境」添加并填写应用地址
            <el-button link type="primary" @click="openEnvironmentSettings">去添加测试环境</el-button>
          </div>
        </el-form-item>
        <el-form-item label="超时（秒）">
          <el-input-number v-model="interfaceTimeout" :min="1" :max="60" />
        </el-form-item>
        <template v-if="!interfaceTarget">
          <el-form-item label="失败重试">
            <el-input-number v-model="interfaceRetry" :min="0" :max="5" />
          </el-form-item>
          <el-form-item label="并发数">
            <el-input-number v-model="interfaceWorkers" :min="1" :max="8" />
          </el-form-item>
        </template>
        <el-alert
          v-if="interfaceEnvKind === 'prod'"
          title="即将向生产环境发起真实请求，请确认接口无副作用。"
          type="warning"
          :closable="false"
          show-icon
        />
      </el-form>
      <template #footer>
        <el-button @click="interfaceDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="interfaceRunning" @click="runInterfaceConfirm">
          开始执行
        </el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="precheckVisible" title="执行前自检" width="720px" class="execution-precheck-dialog">
      <div v-loading="precheckLoading">
        <el-alert v-if="precheckError" :title="precheckError" type="error" show-icon :closable="false" />
        <template v-else-if="precheckResult">
          <el-alert
            :title="precheckResult.canRun
              ? `自检通过：${precheckResult.summary.cases} 条接口用例可执行`
              : `自检未通过：${precheckResult.blockers.length} 项阻塞，请先修复`"
            :type="precheckResult.canRun ? 'success' : 'error'"
            :closable="false"
            show-icon
            class="precheck-summary"
          />
          <el-table :data="precheckResult.items" size="small" border max-height="380">
            <el-table-column prop="label" label="检查项" width="120" />
            <el-table-column label="结论" width="86">
              <template #default="{ row }">
                <el-tag size="small" :type="precheckTagType(row.status)" effect="plain">
                  {{ precheckStatusLabel(row.status) }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="detail" label="说明" min-width="240" show-overflow-tooltip />
            <el-table-column label="修复建议" min-width="220">
              <template #default="{ row }">
                <div class="precheck-fix">
                  <span>{{ row.fix || '-' }}</span>
                  <el-button
                    v-if="row.key === 'env' || row.key === 'auth'"
                    link
                    type="primary"
                    @click="openEnvironmentSettings"
                  >{{ row.key === 'auth' ? '去导入登录态' : '去配置测试环境' }}</el-button>
                </div>
              </template>
            </el-table-column>
          </el-table>
          <div v-if="precheckResult.warnings.length" class="precheck-warnings">
            <el-alert
              v-for="item in precheckResult.warnings"
              :key="item"
              :title="item"
              type="warning"
              :closable="false"
              show-icon
            />
          </div>
        </template>
      </div>
      <template #footer>
        <el-button @click="precheckVisible = false">关闭</el-button>
        <el-button
          type="primary"
          :disabled="!precheckResult?.canRun || !interfaceCaseCount"
          @click="continueAfterPrecheck"
        >
          继续执行
        </el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="runRiskVisible" title="智能加测" width="840px" class="risk-selection-dialog">
      <el-form label-width="100px">
        <el-form-item label="变更范围" required>
          <el-input
            v-model="runRiskScope"
            type="textarea"
            :rows="3"
            placeholder="例如：登录与权限校验改造、支付回调重试"
          />
        </el-form-item>
      </el-form>
      <div v-if="runRiskResult" class="risk-result">
        <div class="risk-summary">
          <span>候选 {{ runRiskResult.total }} 条</span>
          <span>选出 {{ runRiskResult.selected }} 条</span>
          <el-tag size="small" type="danger" effect="plain">P0 必测 {{ runRiskResult.mandatoryP0 }}</el-tag>
        </div>
        <el-table
          ref="runRiskTableRef"
          :data="runRiskResult.items"
          size="small"
          border
          max-height="340"
          row-key="caseId"
          @selection-change="onRunRiskSelectionChange"
        >
          <el-table-column type="selection" width="42" reserve-selection />
          <el-table-column label="优先级" width="82">
            <template #default="{ row }">
              <el-tag size="small" effect="plain">{{ row.priority }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="用例" min-width="220">
            <template #default="{ row }">
              <span class="text-mono">{{ row.caseNo }}</span>
              <span class="risk-case-title">{{ row.title }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="score" label="分值" width="76" align="right" />
          <el-table-column label="理由" min-width="240">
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
      </div>
      <el-empty v-else description="填写变更范围后开始选测" :image-size="72" />
      <template #footer>
        <el-button @click="runRiskVisible = false">关闭</el-button>
        <el-button type="primary" :loading="runRiskLoading" @click="loadRunRiskSelection">开始选测</el-button>
        <el-button
          type="success"
          :disabled="!runRiskResult || !runRiskSelectedIds.length"
          @click="addRiskCases"
        >
          添加到本轮（{{ runRiskSelectedIds.length }}）
        </el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="automationDialogVisible" title="执行自动化脚本" width="560px">
      <el-form label-width="96px">
        <el-form-item label="选择脚本" required>
          <el-select
            v-model="automationSelected"
            multiple
            filterable
            collapse-tags
            collapse-tags-tooltip
            placeholder="选择要执行的自动化脚本"
            style="width: 100%"
            :loading="automationLoading"
          >
            <el-option
              v-for="item in automationScripts"
              :key="item.id"
              :label="`${item.name}（${item.scriptNo}）`"
              :value="item.id"
            />
          </el-select>
          <div v-if="!automationLoading && !automationScripts.length" class="auto-hint">
            当前项目还没有可执行的自动化脚本，请先到「自动化测试」新建脚本。
          </div>
          <div v-else class="auto-hint">
            脚本需先配置覆盖用例方式与覆盖用例值，执行完成后才会按用例回写本轮结果。
          </div>
        </el-form-item>
        <el-form-item label="超时（秒）">
          <el-input-number v-model="automationTimeout" :min="1" :max="7200" />
        </el-form-item>
        <el-alert
          title="执行会投递到任务队列，本页会自动刷新回写结果；也可点投递后的任务号去「任务队列」查看进度。"
          type="info"
          :closable="false"
          show-icon
        />
      </el-form>
      <template #footer>
        <el-button @click="automationDialogVisible = false">取消</el-button>
        <el-button
          type="primary"
          :loading="automationRunning"
          :disabled="!automationSelected.length"
          @click="runAutomationConfirm"
        >
          投递执行（{{ automationSelected.length }}）
        </el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="envDiffVisible" title="环境差异归因" width="920px" top="5vh">
      <div v-loading="envDiffLoading">
        <template v-if="envDiff">
          <el-alert
            v-if="envDiff.message"
            :title="envDiff.message"
            type="info"
            :closable="false"
            show-icon
            style="margin-bottom: 12px"
          />
          <template v-else>
            <div class="envdiff-summary">
              <span class="muted">当前环境：<strong>{{ envDiff.envName || '-' }}</strong></span>
              <el-tag size="small" type="warning" effect="plain">环境敏感 {{ envDiff.summary.envSensitive }}</el-tag>
              <el-tag size="small" type="danger">一致失败 {{ envDiff.summary.consistentFailure }}</el-tag>
              <el-tag size="small" type="success" effect="plain">当前通过 {{ envDiff.summary.currentPassed }}</el-tag>
              <span class="muted">已执行 {{ envDiff.summary.executed }} / {{ envDiff.summary.total }}</span>
              <span class="muted">对比环境：{{ envDiff.baselineEnvs.map((e) => e.envName).join('、') || '-' }}</span>
            </div>
            <el-table :data="envDiff.rows" border stripe size="small" max-height="480">
              <el-table-column prop="caseNo" label="用例编号" width="120" />
              <el-table-column prop="title" label="标题" min-width="160" show-overflow-tooltip />
              <el-table-column label="本环境" width="90">
                <template #default="{ row }">
                  <el-tag size="small" :type="row.currentResult === 'passed' ? 'success' : 'danger'" effect="plain">
                    {{ row.currentResultLabel }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="归因" width="110">
                <template #default="{ row }">
                  <el-tag size="small" :type="envDiffTagType(row.status)">{{ row.statusLabel }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="其他环境最近结论" min-width="260">
                <template #default="{ row }">
                  <el-tag
                    v-for="base in row.baselines"
                    :key="base.envId"
                    size="small"
                    effect="plain"
                    :type="base.result === 'passed' ? 'success' : 'danger'"
                    class="envdiff-chip"
                  >
                    {{ base.envName }}：{{ base.resultLabel }}
                  </el-tag>
                  <span v-if="!row.baselines.length" class="muted">无基线</span>
                </template>
              </el-table-column>
            </el-table>
            <p class="envdiff-hint">
              环境敏感 = 本环境失败、其他环境最近一轮同用例通过，优先排查环境 / 数据 / 配置差异；
              一致失败 = 其他环境也失败，更像产品缺陷。
            </p>
          </template>
        </template>
      </div>
    </el-dialog>

    <EvidenceDrawer
      v-model="evidenceVisible"
      :locator="evidenceLocator"
      title="轮次用例执行证据"
    />

    <InterfaceResultDialog
      v-model="interfaceResultVisible"
      :result="interfaceResult"
      :generating="fixGenerating"
      @generate-fix="generateFixSuggestion"
    />
    <ProdConfirmDialog ref="prodDialog" />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { TableInstance } from 'element-plus'
import { Aim, ArrowLeft, CircleCheck, Cpu, DataAnalysis, Document, Download, Finished, Refresh, VideoPlay } from '@element-plus/icons-vue'
import { automationApi, caseApi, fixSuggestionApi, reportApi, taskApi, testEnvApi, testRunApi } from '@/api'
import { ApiError, ErrorCode } from '@/api/request'
import type {
  AutomationRun,
  AutomationScript,
  EnvDiffResult,
  InterfaceExecution,
  RiskSelectionItem,
  RiskSelectionResult,
  TestEnv,
  TestRun,
  TestRunCase,
} from '@/api/types'
import DetailNotFound from '@/components/DetailNotFound.vue'
import AttachmentManager from '@/components/AttachmentManager.vue'
import EvidenceDrawer from '@/components/EvidenceDrawer.vue'
import InterfaceResultDialog from '@/components/InterfaceResultDialog.vue'
import ProdConfirmDialog from '@/components/ProdConfirmDialog.vue'
import { dateTimeText } from '@/utils/format'
import { fetchAllPages } from '@/utils/fetchAll'

const route = useRoute()
const router = useRouter()

const run = ref<TestRun | null>(null)
const rows = ref<TestRunCase[]>([])
const tableRef = ref<TableInstance>()
const loadedRunId = ref<number | null>(null)
const filterResult = ref('')
const keyword = ref('')
const batchResult = ref('')
const selectedRows = ref<TestRunCase[]>([])
const savedRows = ref<Record<number, string>>({})
const draftVersions = ref<Record<number, number>>({})
const savingAll = ref(false)
const completing = ref(false)
const reporting = ref(false)
const notFound = ref(false)
const evidenceVisible = ref(false)
const evidenceLocator = ref<Record<string, string | number>>({})
const caseDetailVisible = ref(false)
const caseDetailTarget = ref<TestRunCase | null>(null)
const caseExecutionForm = ref<EditableRunCase>({
  result: 'not_executed', actualResult: '', remark: '', executedBy: 'local',
})
const caseExecutionBaseline = ref('')
const savingCaseResult = ref(false)
const caseDetailDirty = computed(() =>
  caseExecutionBaseline.value !== JSON.stringify([
    caseExecutionForm.value.result,
    caseExecutionForm.value.actualResult,
    caseExecutionForm.value.remark,
    caseExecutionForm.value.executedBy || 'local',
  ]),
)

const envOptions = ref<TestEnv[]>([])
const interfaceDialogVisible = ref(false)
const interfaceResultVisible = ref(false)
const interfaceRunning = ref(false)
const prodDialog = ref<InstanceType<typeof ProdConfirmDialog> | null>(null)
const interfaceTarget = ref<TestRunCase | null>(null)
const interfaceEnvId = ref<number | null>(null)
const interfaceTimeout = ref(10)
const interfaceRetry = ref(0)
const interfaceWorkers = ref(1)
const interfaceResult = ref<InterfaceExecution | null>(null)
const fixGenerating = ref(false)

// 批量接口 / 自动化投递后进入队列：用任务号做可见入口，并轮询到终态自动刷新回写
const pendingTaskIds = ref<number[]>([])
let taskPoller: ReturnType<typeof setInterval> | null = null
let taskPollTicks = 0
const TERMINAL_TASK_STATUSES = new Set(['success', 'failed', 'cancelled'])

function startTaskPolling(ids: number[]): void {
  const merged = new Set([
    ...pendingTaskIds.value,
    ...ids.map((id) => Number(id)).filter((id) => Number.isInteger(id) && id > 0),
  ])
  pendingTaskIds.value = [...merged]
  taskPollTicks = 0
  if (taskPoller) return
  taskPoller = setInterval(() => {
    void pollPendingTasks()
  }, 3000)
}

async function pollPendingTasks(): Promise<void> {
  if (!pendingTaskIds.value.length) {
    stopTaskPolling()
    return
  }
  taskPollTicks += 1
  const remaining: number[] = []
  for (const id of pendingTaskIds.value) {
    try {
      const task = await taskApi.get(id)
      if (!TERMINAL_TASK_STATUSES.has(task.status)) {
        remaining.push(id)
      }
    } catch {
      // 任务被删除或无权查看：从轮询里剔除，避免提示条永久停留
    }
  }
  pendingTaskIds.value = remaining
  if (!remaining.length) {
    stopTaskPolling()
    await refreshAfterTasks()
    return
  }
  if (taskPollTicks >= 120) {
    // 约 6 分钟仍未结束，停止轮询，避免无限请求
    stopTaskPolling()
    ElMessage.info('后台任务仍在执行，可稍后手动刷新或到任务队列查看进度')
  }
}

async function refreshAfterTasks(): Promise<void> {
  if (dirtyIds.value.length) {
    // 有未保存编辑时不能整页重载，否则会把用户改的结果冲掉
    ElMessage.info('后台任务已完成；当前有未保存修改，保存或放弃后再刷新即可看到回写')
    return
  }
  await load()
  ElMessage.success('后台任务完成，已刷新回写结果')
}

function stopTaskPolling(): void {
  if (taskPoller) {
    clearInterval(taskPoller)
    taskPoller = null
  }
}

function openTaskQueue(): void {
  const first = pendingTaskIds.value[0]
  void router.push(first ? `/tasks?taskId=${first}` : '/tasks')
}

interface PrecheckItem {
  key: string
  label: string
  status: 'pass' | 'warn' | 'block'
  detail: string
  fix: string
}

interface PrecheckResult {
  canRun: boolean
  blockers: string[]
  warnings: string[]
  items: PrecheckItem[]
  summary: { cases: number; blocked: number; warnings: number }
}

const precheckVisible = ref(false)
const precheckLoading = ref(false)
const precheckResult = ref<PrecheckResult | null>(null)
const precheckError = ref('')

const runRiskVisible = ref(false)
const runRiskScope = ref('')
const runRiskLoading = ref(false)
const runRiskResult = ref<RiskSelectionResult | null>(null)
const runRiskSelectedIds = ref<number[]>([])
const runRiskTableRef = ref<TableInstance>()

const automationRuns = ref<AutomationRun[]>([])
const automationDialogVisible = ref(false)
const automationScripts = ref<AutomationScript[]>([])
const automationSelected = ref<number[]>([])
const automationTimeout = ref(300)
const automationRunning = ref(false)
const automationLoading = ref(false)

const interfaceCaseCount = computed(
  () => rows.value.filter((row) => row.caseType === 'interface').length,
)

const interfaceEnvKind = computed(
  () => envOptions.value.find((env) => env.id === interfaceEnvId.value)?.kind ?? '',
)

const resultOptions = [
  { value: 'not_executed', label: '未执行' },
  { value: 'passed', label: '通过' },
  { value: 'failed', label: '失败' },
  { value: 'blocked', label: '阻塞' },
  { value: 'skipped', label: '跳过' },
]

const filterOptions = [
  ...resultOptions,
  { value: 'pending', label: '待处理（未执行/失败/阻塞）' },
]

type EditableRunCase = Pick<TestRunCase, 'result' | 'actualResult' | 'remark' | 'executedBy'>

function editableSnapshot(row: EditableRunCase): string {
  return JSON.stringify([row.result, row.actualResult, row.remark, row.executedBy || 'local'])
}

const envKindLabels: Record<string, string> = {
  dev: '开发',
  test: '测试',
  staging: '预发',
  prod: '生产',
}

function envKindText(value: string): string {
  return envKindLabels[value] ?? value
}

const runId = computed(() => {
  const id = Number(route.params.id)
  return Number.isInteger(id) && id > 0 ? id : 0
})
let loadSequence = 0
let loadingRunId: number | null = null

const envDiffVisible = ref(false)
const envDiffLoading = ref(false)
const envDiff = ref<EnvDiffResult | null>(null)

function envDiffTagType(status: string): 'warning' | 'danger' | 'success' | 'info' {
  if (status === 'env_sensitive') return 'warning'
  if (status === 'consistent_failure') return 'danger'
  if (status === 'current_passed') return 'success'
  return 'info'
}

async function openEnvDiff(): Promise<void> {
  envDiffVisible.value = true
  envDiffLoading.value = true
  try {
    envDiff.value = await testRunApi.envDiff(runId.value)
  } catch (err) {
    envDiff.value = null
    ElMessage.error(err instanceof Error ? err.message : '加载环境差异归因失败')
  } finally {
    envDiffLoading.value = false
  }
}

const filteredCases = computed(() => {
  const needle = keyword.value.trim().toLowerCase()
  return rows.value.filter((row) => {
    if (filterResult.value === 'pending') {
      if (!['not_executed', 'failed', 'blocked'].includes(row.result)) return false
    } else if (filterResult.value && row.result !== filterResult.value) {
      return false
    }
    if (!needle) return true
    return (
      String(row.title || '').toLowerCase().includes(needle) ||
      String(row.caseNo || '').toLowerCase().includes(needle)
    )
  })
})

const dirtyRows = computed(() =>
  rows.value.filter((row) => savedRows.value[row.id] !== editableSnapshot(row)),
)
const dirtyIds = computed(() => dirtyRows.value.map((row) => row.id))

/** 刷新/返回/路由离开前的统一保护：有未保存回填时先让用户确认。 */
async function confirmDiscardDirty(): Promise<boolean> {
  if (!dirtyIds.value.length) return true
  try {
    await ElMessageBox.confirm(
      `当前有 ${dirtyIds.value.length} 条结果未保存，继续操作会丢失这些修改。`,
      '未保存的修改',
      { type: 'warning', confirmButtonText: '仍然继续', cancelButtonText: '继续编辑' },
    )
    return true
  } catch {
    return false
  }
}

async function refresh(): Promise<void> {
  if (!(await confirmDiscardDirty())) return
  await load()
}
const pendingCount = computed(() =>
  rows.value.filter((row) => ['not_executed', 'failed', 'blocked'].includes(row.result)).length,
)

const passRateText = computed(() => {
  if (!run.value) return '-'
  const executed = run.value.total - run.value.notExecuted
  if (!executed) return '-'
  return `${Math.round((run.value.passed / executed) * 100)}%`
})

const executedPercent = computed(() => {
  if (!run.value || !run.value.total) return 0
  return Math.round(((run.value.total - run.value.notExecuted) / run.value.total) * 100)
})

function runStatusText(value: string): string {
  return { pending: '待开始', running: '执行中', completed: '已完成', aborted: '已中止' }[value] ?? value
}

function runStatusType(value: string): 'success' | 'warning' | 'info' | 'danger' {
  if (value === 'completed') return 'success'
  if (value === 'running') return 'warning'
  if (value === 'aborted') return 'danger'
  return 'info'
}

function resultClass(value: string): string {
  if (value === 'passed') return 'result-pass'
  if (value === 'failed') return 'result-fail'
  if (value === 'blocked') return 'result-block'
  return ''
}

async function load(): Promise<void> {
  const sequence = ++loadSequence
  const id = runId.value
  loadingRunId = id
  notFound.value = false
  if (!id) {
    run.value = null
    rows.value = []
    notFound.value = true
    loadingRunId = null
    return
  }
  try {
    const detail = await testRunApi.get(id)
    if (sequence !== loadSequence || runId.value !== id) return
    const nextRows = (detail.cases ?? []).map((item) => ({ ...item }))
    run.value = detail
    rows.value = nextRows
    savedRows.value = Object.fromEntries(nextRows.map((row) => [row.id, editableSnapshot(row)]))
    draftVersions.value = {}
    loadedRunId.value = id
    caseDetailVisible.value = false
    caseDetailTarget.value = null
    if (!envOptions.value.length) {
      await loadEnvs()
    }
    await loadAutomationRuns(id)
  } catch (err) {
    if (sequence !== loadSequence || runId.value !== id) return
    if (err instanceof ApiError && err.code === ErrorCode.RESOURCE_NOT_FOUND) {
      run.value = null
      notFound.value = true
      return
    }
    ElMessage.error(err instanceof Error ? err.message : '加载轮次失败')
  } finally {
    if (sequence === loadSequence) loadingRunId = null
  }
}

async function loadAutomationRuns(id = runId.value): Promise<void> {
  if (!id) return
  try {
    const payload = await testRunApi.automationRuns(id)
    if (runId.value === id) automationRuns.value = payload.list ?? []
  } catch {
    if (runId.value === id) automationRuns.value = []
  }
}

function markDirty(row: TestRunCase): void {
  draftVersions.value = {
    ...draftVersions.value,
    [row.id]: (draftVersions.value[row.id] ?? 0) + 1,
  }
}

async function saveAll(): Promise<boolean> {
  if (!dirtyRows.value.length) return true
  savingAll.value = true
  try {
    const entries = dirtyRows.value.map((row) => ({
      id: row.id,
      result: row.result,
      actualResult: row.actualResult,
      remark: row.remark,
      executedBy: row.executedBy || 'local',
      version: draftVersions.value[row.id] ?? 0,
    }))
    const payload = await testRunApi.batchRecord(runId.value, entries)
    const updated = new Set(payload.updated.map(Number))
    for (const entry of entries) {
      if (!updated.has(entry.id)) continue
      savedRows.value = {
        ...savedRows.value,
        [entry.id]: editableSnapshot(entry),
      }
    }
    if (run.value) {
      run.value = { ...run.value, ...payload.run, cases: rows.value }
    }
    if (payload.skipped.length) {
      ElMessage.warning(`已保存 ${payload.updated.length} 条，${payload.skipped.length} 条未保存，请检查后重试`)
    } else {
      ElMessage.success(`已保存 ${payload.updated.length} 条结果`)
    }
    tableRef.value?.clearSelection()
    return dirtyRows.value.length === 0
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存结果失败')
    return false
  } finally {
    savingAll.value = false
  }
}

function onSelectionChange(selection: TestRunCase[]): void {
  selectedRows.value = selection
}

function interfaceHint(row: TestRunCase): string {
  const extra = row.extra ?? {}
  const method = extra['请求方式'] || extra['请求方法'] || 'GET'
  const url = extra['接口URL'] || '未配置接口URL'
  return `${method} ${url}`
}

async function loadEnvs(): Promise<void> {
  try {
    const result = await testEnvApi.list()
    envOptions.value = result.list
  } catch {
    envOptions.value = []
  }
}

function openEnvironmentSettings(): void {
  interfaceDialogVisible.value = false
  precheckVisible.value = false
  void router.push('/environments')
}

function openInterface(row?: TestRunCase): void {
  interfaceTarget.value = row ?? null
  interfaceEnvId.value = run.value?.envId ?? envOptions.value[0]?.id ?? null
  interfaceTimeout.value = 10
  interfaceRetry.value = 0
  interfaceWorkers.value = 1
  interfaceDialogVisible.value = true
}

function precheckTagType(status: string): 'success' | 'warning' | 'danger' {
  if (status === 'pass') return 'success'
  if (status === 'warn') return 'warning'
  return 'danger'
}

function precheckStatusLabel(status: string): string {
  return { pass: '通过', warn: '预警', block: '阻塞' }[status] ?? status
}

async function openPrecheck(): Promise<void> {
  precheckVisible.value = true
  precheckLoading.value = true
  precheckResult.value = null
  precheckError.value = ''
  try {
    precheckResult.value = await testRunApi.precheck(runId.value, {
      envId: run.value?.envId ?? undefined,
    })
  } catch (err) {
    precheckError.value = err instanceof Error ? err.message : '执行前自检失败'
  } finally {
    precheckLoading.value = false
  }
}

function continueAfterPrecheck(): void {
  if (!precheckResult.value?.canRun) {
    ElMessage.warning('自检仍有阻塞项，请先修复后再执行')
    return
  }
  if (!interfaceCaseCount.value) {
    ElMessage.warning('本轮没有接口用例可批量执行')
    return
  }
  precheckVisible.value = false
  openInterface()
}

function openRunRiskSelection(): void {
  runRiskVisible.value = true
  runRiskScope.value = ''
  runRiskResult.value = null
  runRiskSelectedIds.value = []
}

async function loadRunRiskSelection(): Promise<void> {
  const projectId = run.value?.projectId
  if (!projectId) {
    ElMessage.warning('缺少项目上下文，无法智能选测')
    return
  }
  if (!runRiskScope.value.trim()) {
    ElMessage.warning('请填写变更范围描述')
    return
  }
  runRiskLoading.value = true
  try {
    const result = await caseApi.riskSelection({
      projectId,
      versionId: run.value?.versionId ?? undefined,
      changeScope: runRiskScope.value.trim(),
      limit: 50,
    })
    runRiskResult.value = result
    runRiskSelectedIds.value = result.items.map((item) => item.caseId)
    await nextTick()
    runRiskTableRef.value?.clearSelection()
    runRiskTableRef.value?.toggleAllSelection()
  } catch (err) {
    runRiskResult.value = null
    runRiskSelectedIds.value = []
    ElMessage.error(err instanceof Error ? err.message : '智能选测失败')
  } finally {
    runRiskLoading.value = false
  }
}

function onRunRiskSelectionChange(rows: RiskSelectionItem[]): void {
  runRiskSelectedIds.value = rows.map((row) => row.caseId)
}

async function addRiskCases(): Promise<void> {
  if (!runRiskSelectedIds.value.length) {
    ElMessage.warning('请先勾选要加入本轮的用例')
    return
  }
  try {
    const payload = await testRunApi.addCases(runId.value, {
      caseIds: runRiskSelectedIds.value,
    })
    const skipped = payload.skipped?.length ? `，跳过 ${payload.skipped.length} 条` : ''
    ElMessage.success(`已向本轮添加 ${payload.count} 条用例${skipped}`)
    runRiskVisible.value = false
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '添加用例失败')
  }
}

async function runInterfaceConfirm(): Promise<void> {
  if (!interfaceEnvId.value) {
    ElMessage.warning('请先选择执行环境')
    return
  }
  if (interfaceEnvKind.value === 'prod') {
    const ok = (await prodDialog.value?.open(
      '即将向生产环境发起真实接口请求，请确认接口无副作用。',
    )) ?? false
    if (!ok) {
      return
    }
  }
  interfaceRunning.value = true
  try {
    if (interfaceTarget.value) {
      const detail = await testRunApi.runInterfaceCase(runId.value, interfaceTarget.value.id, {
        envId: interfaceEnvId.value,
        timeoutSeconds: interfaceTimeout.value,
      })
      interfaceResult.value = detail
      interfaceResultVisible.value = true
      interfaceDialogVisible.value = false
      await load()
    } else {
      const payload = await testRunApi.runInterfaceBatch(runId.value, {
        envId: interfaceEnvId.value,
        timeoutSeconds: interfaceTimeout.value,
        retry: interfaceRetry.value,
        workers: interfaceWorkers.value,
      })
      if ('total' in payload) {
        const flakyCount = payload.details.filter((item) => item.flaky).length
        ElMessage.success(
          `批量执行完成：通过 ${payload.passed} 条，失败 ${payload.failed} 条` +
            (flakyCount ? `，其中 ${flakyCount} 条重试后通过（flaky）` : ''),
        )
        await load()
      } else {
        startTaskPolling([payload.task.id])
        ElMessage.success(`已投递后台任务 #${payload.task.id}，完成后会自动刷新回写结果`)
      }
      interfaceDialogVisible.value = false
    }
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '接口执行失败')
  } finally {
    interfaceRunning.value = false
  }
}

async function generateFixSuggestion(executionId: number): Promise<void> {
  const projectId = run.value?.projectId
  if (!projectId) {
    ElMessage.warning('缺少项目上下文，无法生成修复建议')
    return
  }
  fixGenerating.value = true
  try {
    const result = await fixSuggestionApi.generate({ executionId, projectId })
    if (result.generated) {
      ElMessage.success(`已生成修复建议 ${result.suggestion?.suggestionNo ?? ''}，请到「修复建议」页审核`)
    } else {
      ElMessage.warning(result.message || '暂无可用 AI 模型，已给出规则 diff')
    }
    interfaceResultVisible.value = false
    router.push('/fix-suggestions')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '生成修复建议失败')
  } finally {
    fixGenerating.value = false
  }
}

async function openAutomation(): Promise<void> {  automationSelected.value = []
  automationTimeout.value = 300
  automationLoading.value = true
  automationDialogVisible.value = true
  try {
    automationScripts.value = await fetchAllPages((pageNum, pageSize) =>
      automationApi.list({
        projectId: run.value?.projectId,
        status: 'ready',
        pageNum,
        pageSize,
      }))
  } catch (err) {
    automationScripts.value = []
    ElMessage.error(err instanceof Error ? err.message : '加载自动化脚本失败')
  } finally {
    automationLoading.value = false
  }
}

async function runAutomationConfirm(): Promise<void> {
  if (!automationSelected.value.length) {
    return
  }
  automationRunning.value = true
  try {
    const payload = await testRunApi.runAutomation(runId.value, {
      scriptIds: automationSelected.value,
      timeoutSeconds: automationTimeout.value,
    })
    if ('queued' in payload) {
      startTaskPolling(payload.tasks.map((task) => Number(task.id)))
      ElMessage.success(`已投递 ${payload.tasks.length} 个后台任务，完成后会自动刷新回写`)
    } else {
      ElMessage.success(`执行完成，共 ${payload.total} 个脚本，结果已回写`)
    }
    automationDialogVisible.value = false
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '执行自动化失败')
  } finally {
    automationRunning.value = false
  }
}

function autoRunStatusText(status: string): string {
  return (
    { running: '执行中', success: '成功', failed: '失败', timeout: '超时', error: '启动失败' }[status] ??
    status
  )
}

function autoRunTagType(status: string): 'success' | 'danger' | 'warning' | 'info' {
  if (status === 'success') return 'success'
  if (status === 'failed' || status === 'error') return 'danger'
  if (status === 'timeout') return 'warning'
  return 'info'
}

function writebackTagType(status: string): 'success' | 'danger' | 'warning' | 'info' {
  if (status === 'parsed') return 'success'
  if (status === 'partial') return 'warning'
  if (status === 'fallback' || status === 'failed') return 'danger'
  return 'info'
}

function applyBatchResult(): void {
  if (!batchResult.value || !selectedRows.value.length) return
  for (const row of selectedRows.value) {
    row.result = batchResult.value
    markDirty(row)
  }
  ElMessage.info(`已在本地更新 ${selectedRows.value.length} 条，请点击「保存结果」后提交`)
  batchResult.value = ''
}

async function createBug(row: TestRunCase): Promise<void> {
  // 后端按库中结果判断能否转缺陷：先把本地未保存的结果落库，否则必然报“只有失败的用例才能转缺陷”。
  if (dirtyIds.value.length && !(await saveAll())) return
  try {
    const payload = await testRunApi.createBug(runId.value, row.id)
    ElMessage.success(payload.created ? `已创建缺陷 ${payload.bugNo}` : `已关联缺陷 ${payload.bugNo}`)
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '创建缺陷失败')
  }
}

async function removeCase(row: TestRunCase): Promise<void> {
  if (!(await confirmDiscardDirty())) return
  try {
    await ElMessageBox.confirm(`确定从本轮移除用例「${row.title}」？`, '移除确认', { type: 'warning' })
  } catch {
    return
  }
  try {
    await testRunApi.removeCase(runId.value, row.id)
    ElMessage.success('已移除')
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '移除失败')
  }
}

async function complete(): Promise<void> {
  const dirtyCount = dirtyIds.value.length
  try {
    await ElMessageBox.confirm(
      dirtyCount
        ? `当前有 ${dirtyCount} 条未保存修改，将先保存再完成。完成后本轮会记录完成时间并冻结结果，之后不能再修改。`
        : '完成后本轮会记录完成时间并冻结结果，之后不能再修改。',
      '完成轮次',
      { type: 'info' },
    )
  } catch {
    return
  }
  completing.value = true
  try {
    if (dirtyCount && !(await saveAll())) return
    if (dirtyIds.value.length) {
      ElMessage.warning('仍有未保存的结果，已取消完成操作')
      return
    }
    await testRunApi.complete(runId.value)
    ElMessage.success('轮次已完成，结果已冻结')
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '完成失败')
  } finally {
    completing.value = false
  }
}

function exportResult(): void {
  // 带上 projectId：后端据此校验轮次归属，避免拿到 id 就能导出别的项目的结果
  window.open(
    testRunApi.exportUrl(runId.value, { format: 'csv', projectId: run.value?.projectId }),
    '_blank',
  )
}

async function generateRunReport(): Promise<void> {
  if (!run.value) return
  reporting.value = true
  try {
    const report = await reportApi.generate({
      projectId: run.value.projectId,
      reportType: 'iteration',
      sourceType: 'run',
      sourceId: run.value.id,
    })
    ElMessage.success(`已生成轮次报告 ${report.reportNo}`)
    void router.push(`/reports/${report.id}`)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '生成报告失败')
  } finally {
    reporting.value = false
  }
}

function openCase(row: TestRunCase): void {
  caseDetailTarget.value = row
  caseExecutionForm.value = {
    result: row.result,
    actualResult: row.actualResult,
    remark: row.remark,
    executedBy: row.executedBy || 'local',
  }
  caseExecutionBaseline.value = JSON.stringify([
    row.result, row.actualResult, row.remark, row.executedBy || 'local',
  ])
  caseDetailVisible.value = true
}

async function openCaseAsset(row: TestRunCase): Promise<void> {
  if (caseDetailDirty.value) {
    try {
      await ElMessageBox.confirm('当前执行结果尚未保存，确定放弃修改并查看用例资产吗？', '放弃修改', { type: 'warning' })
    } catch {
      return
    }
  }
  caseDetailVisible.value = false
  await router.push({ name: 'test-case-detail', params: { id: row.caseId } })
}

async function requestCaseDetailClose(): Promise<void> {
  if (!caseDetailDirty.value) {
    caseDetailVisible.value = false
    return
  }
  try {
    await ElMessageBox.confirm('当前执行结果尚未保存，确定放弃修改吗？', '放弃修改', {
      type: 'warning', confirmButtonText: '放弃修改', cancelButtonText: '继续编辑',
    })
    caseDetailVisible.value = false
  } catch {
    // 继续编辑，保留当前表单内容
  }
}

function beforeCaseDetailClose(done: () => void): void {
  if (!caseDetailDirty.value) {
    done()
    return
  }
  void ElMessageBox.confirm('当前执行结果尚未保存，确定放弃修改吗？', '放弃修改', {
    type: 'warning', confirmButtonText: '放弃修改', cancelButtonText: '继续编辑',
  })
    .then(() => done())
    .catch(() => undefined)
}

async function saveCaseResult(): Promise<void> {
  const target = caseDetailTarget.value
  const runIdSnapshot = runId.value
  if (!target || !runIdSnapshot) return
  savingCaseResult.value = true
  try {
    const entry = {
      ...caseExecutionForm.value,
      executedBy: caseExecutionForm.value.executedBy || 'local',
    }
    const payload = await testRunApi.recordCase(runIdSnapshot, target.id, entry)
    if (runId.value !== runIdSnapshot) return
    rows.value = rows.value.map((row) => row.id === target.id ? payload.runCase : row)
    if (run.value) run.value = { ...run.value, ...payload.run, cases: rows.value }
    savedRows.value = {
      ...savedRows.value,
      [target.id]: editableSnapshot(payload.runCase),
    }
    caseExecutionBaseline.value = JSON.stringify([
      payload.runCase.result,
      payload.runCase.actualResult,
      payload.runCase.remark,
      payload.runCase.executedBy || 'local',
    ])
    caseExecutionForm.value = {
      result: payload.runCase.result,
      actualResult: payload.runCase.actualResult,
      remark: payload.runCase.remark,
      executedBy: payload.runCase.executedBy || 'local',
    }
    caseDetailVisible.value = false
    ElMessage.success('执行结果已保存')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存执行结果失败')
  } finally {
    savingCaseResult.value = false
  }
}

function openBug(bugId: number): void {
  void router.push({ name: 'bug-detail', params: { id: bugId } })
}

function openEvidence(row: TestRunCase): void {
  evidenceLocator.value = { runCaseId: row.id }
  evidenceVisible.value = true
}

async function goBack(): Promise<void> {
  if (!(await confirmDiscardDirty())) return
  void router.push({ name: 'test-plans' })
}

// keep-alive 下路由参数会随其他页面变化，只有仍停留在轮次页时才重新加载
watch(runId, () => {
  if (route.name === 'test-run-detail' && loadedRunId.value !== runId.value && loadingRunId !== runId.value) {
    void load()
  }
})

onMounted(load)

onMounted(() => {
  window.addEventListener('beforeunload', beforeUnload)
})

onBeforeUnmount(() => {
  window.removeEventListener('beforeunload', beforeUnload)
  stopTaskPolling()
})

onBeforeRouteLeave(async () => await confirmDiscardDirty())

function beforeUnload(event: BeforeUnloadEvent): void {
  if (!dirtyIds.value.length) return
  event.preventDefault()
  event.returnValue = ''
}

onDeactivated(stopTaskPolling)

onActivated(() => {
  if (route.name === 'test-run-detail' && loadedRunId.value !== runId.value && loadingRunId !== runId.value) {
    void load()
  }
  // 切回本页时恢复未结束的任务轮询，提示条不会永久停在那里
  if (pendingTaskIds.value.length && !taskPoller) {
    startTaskPolling([])
  }
})
</script>

<style scoped>
.task-queue-alert {
  margin-bottom: 12px;
}

.run-case-detail__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--el-border-color-lighter);
}

.run-case-detail__head h3 {
  margin: 6px 0 0;
  font-size: 18px;
  line-height: 1.5;
}

.run-case-detail__no {
  color: var(--el-color-primary);
  font-family: var(--el-font-family-mono, monospace);
}

.run-case-detail__notice {
  margin-top: 16px;
}

.run-case-detail__section {
  margin-top: 22px;
}

.run-case-detail__section h4 {
  margin: 0 0 10px;
  font-size: 14px;
}

.run-case-detail__text,
.run-case-detail__expected {
  margin: 0;
  line-height: 1.8;
  white-space: pre-wrap;
}

.run-case-detail__expected {
  margin-top: 10px;
}

.run-case-detail__footer-spacer {
  flex: 1;
}

.envdiff-summary {
  display: flex;
  gap: 12px;
  align-items: center;
  flex-wrap: wrap;
  margin-bottom: 12px;
}

.precheck-summary {
  margin-bottom: 10px;
}

.precheck-fix {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
  line-height: 1.5;
}

.precheck-warnings {
  display: flex;
  flex-direction: column;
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

.envdiff-chip {
  margin-right: 6px;
  margin-bottom: 4px;
}

.envdiff-hint {
  margin: 10px 0 0;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.title-wrap {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.summary {
  margin-bottom: 12px;
}

.save-all {
  margin-left: auto;
}

.summary-grid {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 12px;
}

.summary-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 8px 10px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: var(--el-fill-color-lighter);
  color: inherit;
  font: inherit;
  text-align: left;
}

.summary-item--filter {
  cursor: pointer;
}

.summary-item--filter:hover,
.summary-item--active {
  border-color: var(--el-color-primary);
}

.summary-item--filter:focus-visible {
  outline: 2px solid var(--el-color-primary);
  outline-offset: 2px;
}

.summary-item strong {
  font-size: 20px;
}

.summary-item.ok strong {
  color: var(--el-color-success);
}

.summary-item.bad strong {
  color: var(--el-color-danger);
}

.summary-item.warn strong {
  color: var(--el-color-warning);
}

.summary-label {
  font-size: 12px;
  color: var(--aitp-text-weak);
}

.summary-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  margin-top: 10px;
  font-size: 12px;
  color: var(--aitp-text-weak);
}

.case-title {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.case-name {
  height: auto;
  margin: 0;
  padding: 0;
  overflow: hidden;
  color: inherit;
  font-size: inherit;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.case-sub {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 3px;
  font-size: 12px;
  color: var(--aitp-text-weak);
}

.iface-hint {
  font-family: monospace;
}

.env-hint {
  margin-top: 8px;
  padding: 8px 11px 8px 12px;
  border: 1px solid color-mix(in srgb, var(--aitp-note-warning) 16%, transparent);
  border-left: 3px solid var(--aitp-note-warning);
  border-radius: 10px;
  background: color-mix(in srgb, var(--aitp-note-warning) 5%, var(--aitp-panel));
  font-size: 12.5px;
  line-height: 1.55;
  color: var(--aitp-text);
}

.auto-panel {
  margin-top: 12px;
}

.auto-panel__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}

.auto-panel__head h3 {
  margin: 0;
  font-size: 15px;
}

.auto-script {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.auto-hint {
  width: 100%;
  margin-top: 4px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--el-text-color-secondary);
}

.result-pass :deep(.el-select__wrapper) {
  box-shadow: 0 0 0 1px var(--el-color-success) inset;
}

.result-fail :deep(.el-select__wrapper) {
  box-shadow: 0 0 0 1px var(--el-color-danger) inset;
}

.result-block :deep(.el-select__wrapper) {
  box-shadow: 0 0 0 1px var(--el-color-warning) inset;
}
</style>
