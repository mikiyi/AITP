<template>
  <div class="page">
    <div class="page-header">
      <h2 class="page-title">
        {{ spec?.label ?? capability }}
        <el-tag v-if="spec" size="small" effect="plain" class="cap-tag">{{ spec.goal }}</el-tag>
      </h2>
      <div class="toolbar" style="margin: 0">
        <ProjectSwitcher />
        <el-button :icon="Back" @click="router.push('/lab')">返回实验室</el-button>
      </div>
    </div>

    <p v-if="spec" class="cap-sub">
      <span class="cap-sub__prompt">{{ dataMode === 'files' ? '本地构造' : dataMode === 'samples' ? '本地脱敏' : dataMode === 'pool' ? '共享复用' : spec.promptCode }}</span>
      <span class="cap-sub__desc">{{ capSubDesc }}</span>
    </p>

    <!-- 测试数据生成分两条路径：SQL 走大模型，文件走本地构造，两者输入完全不同 -->
    <el-radio-group
      v-if="capability === 'test_data_generation'"
      v-model="dataMode"
      class="cap-mode"
      size="small"
    >
      <el-radio-button value="sql">SQL 造数</el-radio-button>
      <el-radio-button value="files">测试文件生成</el-radio-button>
      <el-radio-button value="samples">脱敏样本</el-radio-button>
      <el-radio-button value="pool">数据池</el-radio-button>
    </el-radio-group>

    <TestDataFilesPanel v-if="dataMode === 'files'" :module-id="moduleId" />
    <TestDataSamplesPanel v-else-if="dataMode === 'samples'" />
    <TestDataPoolPanel v-else-if="dataMode === 'pool'" />

    <div v-else class="cap-layout">
      <div class="panel panel-pad cap-input">
        <el-form label-width="120px" label-position="right">
          <el-form-item label="功能点">
            <el-select v-model="moduleId" clearable filterable placeholder="选择功能点（可选）">
              <el-option
                v-for="item in moduleOptions"
                :key="item.id"
                :label="item.path"
                :value="item.id"
              />
            </el-select>
          </el-form-item>

          <el-form-item label="版本">
            <el-select v-model="versionId" clearable filterable placeholder="采纳资产时自动带上该版本">
              <el-option
                v-for="item in versionOptions"
                :key="item.value"
                :label="item.label"
                :value="item.value"
              />
            </el-select>
          </el-form-item>

          <el-form-item v-for="field in fields" :key="field.name">
            <template #label>
              <span class="cap-field-label">
                <span class="cap-field-label__text">{{ field.label }}</span>
                <el-tag
                  v-if="isOptionalVariable(field.name)"
                  size="small"
                  type="info"
                  effect="plain"
                  class="cap-field-optional"
                >
                  选填
                </el-tag>
              </span>
            </template>
            <el-select
              v-if="field.type === 'select'"
              v-model="values[field.name]"
              class="cap-field-select"
              :placeholder="field.placeholder ?? '请选择'"
            >
              <el-option
                v-for="option in visibleOptions(field, formContext)"
                :key="option.value"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
            <el-select
              v-else-if="field.type === 'multiselect'"
              v-model="multiValues[field.name]"
              class="cap-field-select"
              multiple
              collapse-tags
              collapse-tags-tooltip
              :placeholder="field.placeholder ?? '可多选'"
            >
              <el-option
                v-for="option in visibleOptions(field, formContext)"
                :key="option.value"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
            <el-input
              v-else-if="field.type === 'textarea'"
              v-model="values[field.name]"
              type="textarea"
              :rows="field.rows ?? 6"
              :placeholder="textareaHint(field.placeholder)"
            />
            <el-input
              v-else-if="field.type === 'number'"
              v-model="values[field.name]"
              type="number"
              :placeholder="field.placeholder"
            />
            <el-input v-else v-model="values[field.name]" :placeholder="field.placeholder" />
          </el-form-item>

          <el-form-item v-if="capability === 'xmind_to_case'" label="XMind 文件">
            <el-upload
              :show-file-list="false"
              :http-request="uploadXmind"
              accept=".xmind"
            >
              <el-button :icon="Upload" :loading="parsing">上传 .xmind</el-button>
            </el-upload>
            <el-button link type="primary" :loading="parsing" @click="parseOutlineText">
              解析粘贴的大纲
            </el-button>
          </el-form-item>

          <el-form-item label="附件">
            <div class="cap-attachments">
              <div class="cap-attachments__actions">
                <el-upload
                  :show-file-list="false"
                  :http-request="uploadDocumentFile"
                  :accept="DOC_ACCEPT"
                >
                  <el-button :icon="Document" :loading="importing">导入文档</el-button>
                </el-upload>
                <el-upload
                  :show-file-list="false"
                  :http-request="uploadImageFile"
                  :accept="IMAGE_ACCEPT"
                >
                  <el-button :icon="Picture" :loading="uploadingImage">上传图片</el-button>
                </el-upload>
                <span class="cap-attachments__hint">也可直接 Ctrl+V 粘贴图片</span>
              </div>

              <div v-if="documents.length" class="cap-attachments__docs">
                <el-tag
                  v-for="item in documents"
                  :key="item.attachmentId"
                  size="small"
                  type="info"
                  effect="plain"
                  class="cap-attachments__doc"
                >
                  {{ item.fileName }}（{{ item.chars }} 字）
                </el-tag>
              </div>

              <div v-if="images.length" class="cap-attachments__list">
                <div v-for="item in images" :key="item.attachmentId" class="cap-attachment">
                  <img :src="item.previewUrl" class="cap-attachment__thumb" alt="附件预览" />
                  <div class="cap-attachment__meta">
                    <span class="cap-attachment__name">{{ item.fileName }}</span>
                    <el-tag
                      size="small"
                      :type="item.watermarkApplied ? 'success' : 'info'"
                      effect="plain"
                    >
                      {{ item.watermarkApplied ? '已去水印' : '未发现水印' }}
                    </el-tag>
                  </div>
                  <el-button link type="danger" @click="removeImage(item.attachmentId)">移除</el-button>
                </div>
              </div>
            </div>
          </el-form-item>

          <el-form-item v-if="templateKind" label="产出物模板">
            <div class="cap-template">
              <el-switch v-model="useTemplate" @change="onTemplateToggle" />
              <template v-if="useTemplate">
                <el-select
                  v-model="templateId"
                  class="cap-template__select"
                  placeholder="选择同类模板"
                  :loading="templateLoading"
                >
                  <el-option
                    v-for="item in templateOptions"
                    :key="item.id"
                    :label="item.name"
                    :value="item.id"
                  >
                    <span>{{ item.name }}</span>
                    <span class="cap-template__kind">{{ item.kindLabel }}</span>
                  </el-option>
                </el-select>
                <el-button link type="primary" @click="router.push('/settings/templates')">
                  管理模板
                </el-button>
              </template>
              <span class="cap-template__hint">
                开启后 AI 按模板的文档风格、格式与字号输出，产出可直接导出
              </span>
            </div>
          </el-form-item>

          <PromptOptimizer
            v-model="values[primaryField]"
            :capability="capability"
          />

          <el-form-item>
            <div class="cap-actions">
              <el-button
                type="primary"
                :icon="Promotion"
                :loading="running"
                @click="run"
              >
                执行
              </el-button>
              <el-button
                v-if="running"
                :icon="CircleClose"
                :loading="stopping"
                @click="stop"
              >
                停止
              </el-button>
              <span class="cap-actions__hint">执行结果在右侧产出区，复制 / 采纳 / 入库都在那边</span>
            </div>
          </el-form-item>
        </el-form>

        <el-alert
          v-if="egressWarning"
          type="warning"
          :closable="false"
          show-icon
          :title="egressWarning"
          class="egress-alert"
        />
        <el-alert
          v-if="reviewRequired"
          type="warning"
          :closable="false"
          show-icon
          title="【需人工复核】结论含 P0/P1 或提示词测试结果，采纳前请人工确认"
          class="egress-alert"
        />
      </div>

      <div class="panel panel-pad cap-output">
        <div class="cap-output__head">
          <el-radio-group v-model="outputTab" size="small">
            <el-radio-button value="current">本次产出</el-radio-button>
            <el-radio-button value="history">历史产出（{{ historyTotal }}）</el-radio-button>
          </el-radio-group>

          <template v-if="outputTab === 'current'">
            <el-tag v-if="cancelled && !running" type="info" size="small">已取消</el-tag>
            <el-tag v-if="loadedRecordId" type="info" size="small">流水线产出 · 记录 #{{ loadedRecordId }}</el-tag>
            <el-tag v-if="adoptedSummary" type="success" size="small">已采纳：{{ adoptedSummary }}</el-tag>
            <el-tag v-if="maskNotice" type="success" effect="plain" size="small">
              {{ maskNotice }}
            </el-tag>
            <span v-if="model" class="muted">模型：{{ model }}</span>
            <span v-if="latencyMs" class="muted">耗时 {{ latencyMs }} ms</span>
            <el-button v-if="reasoning" link type="primary" @click="reasoningVisible = true">
              查看推理过程
            </el-button>
            <!-- 产出格式切换：默认 markdown，可切 JSON 看结构化原文 -->
            <el-radio-group
              v-if="output"
              v-model="outputViewFormat"
              size="small"
              class="cap-format-toggle"
            >
              <el-radio-button value="markdown">Markdown</el-radio-button>
              <el-radio-button value="json">JSON</el-radio-button>
            </el-radio-group>
          </template>
          <template v-else>
            <span class="muted">每次执行的原文都留在这里，可回看、复制、下载</span>
            <el-button link :icon="Refresh" :loading="historyLoading" @click="loadHistory(historyPage)">
              刷新
            </el-button>
          </template>
        </div>

        <el-alert
          v-if="outputTab === 'current' && outputIssue === 'interrupted'"
          type="warning"
          show-icon
          :closable="false"
          class="cap-output__issue"
          title="产出不完整：本次执行已中断或取消"
          description="采纳、导出等基于完整产出的操作已禁用。请重新生成；确需留档可先复制原文并自行核对截断位置。"
        >
          <el-button link type="warning" @click="copyInterruptedOutput">复制原文（需确认）</el-button>
        </el-alert>
        <el-alert
          v-else-if="outputTab === 'current' && outputIssue === 'invalid_json'"
          type="error"
          show-icon
          :closable="false"
          class="cap-output__issue"
          title="产出无法按 JSON 用例采纳"
          description="导出可能仍可用；请切换「查看原文」定位格式问题，或重新生成后再采纳。"
        >
          <el-button link type="primary" @click="outputViewFormat = 'markdown'">查看原文</el-button>
        </el-alert>
        <el-alert
          v-if="outputTab === 'current' && reviewUnknown && finished"
          type="warning"
          show-icon
          :closable="false"
          class="cap-output__issue"
          title="审核状态未知"
          description="本次落库的记录未带复核标记，请按强制人审能力处理：确认产出后再采纳/入库。"
        />

        <!-- 产出物操作：都是对本次产出的处理，放在产出区而不是输入表单里 -->
        <div v-if="outputTab === 'current'" class="cap-output__actions">
          <el-button :icon="CopyDocument" :disabled="!output || interrupted" @click="copyOutput">复制</el-button>
          <el-button :icon="Download" :disabled="!output || interrupted" @click="download">下载</el-button>
          <el-button
            v-if="excelCapable"
            :icon="Grid"
            :loading="exportingExcel"
            :disabled="!finished || !output"
            @click="exportExcel"
          >
            导出 Excel
          </el-button>
          <el-button
            v-if="wordCapable"
            :icon="Document"
            :loading="exportingWord"
            :disabled="!finished || !output"
            @click="exportWord()"
          >
            导出 Word
          </el-button>
          <el-button
            v-if="capability === 'testpoint_generation'"
            :icon="Download"
            :loading="exportingXmind"
            :disabled="!finished || !mindNodes.length"
            @click="exportXmind"
          >
            导出 Xmind
          </el-button>
          <el-button :icon="Collection" :disabled="!finished || !output || isAdopted('knowledge')" @click="saveToKnowledge">
            加入知识库
          </el-button>
          <el-button :icon="DocumentAdd" :disabled="!finished || !output || isAdopted('requirement')" @click="openAdoptAsset('requirement')">
            添加需求
          </el-button>
          <el-button
            :icon="Warning"
            type="warning"
            plain
            :disabled="!finished || !output || isAdopted('bug')"
            @click="openAdoptAsset('bug')"
          >
            添加缺陷
          </el-button>
          <el-button :icon="Refresh" :disabled="!finished || !output || isAdopted('regression')" @click="openAdoptAsset('regression')">
            添加回归清单
          </el-button>
          <el-button
            v-if="capability === 'sql_analysis'"
            :icon="DataLine"
            :disabled="!finished || !output || isAdopted('sql_analysis')"
            @click="openAdoptAsset('sql')"
          >
            添加 SQL 分析
          </el-button>
          <el-button
            v-if="spec?.adoptable"
            type="success"
            :icon="Select"
            :disabled="!finished || !output || isAdopted('case')"
            @click="openAdopt"
          >
            采纳为用例
          </el-button>
          <el-button
            v-if="capability === 'report_generation'"
            type="success"
            :icon="Select"
            :disabled="!finished || !output || isAdopted('report')"
            @click="openAdoptReport"
          >
            采纳为报告
          </el-button>
          <el-button
            v-if="capability === 'test_data_generation' && dataMode === 'sql'"
            :icon="FolderAdd"
            type="success"
            :loading="importingSqlScript"
            :disabled="!finished || !output || isAdopted('sql_script')"
            @click="importToSqlScript"
          >
            添加为数据库脚本
          </el-button>
          <el-button
            v-if="capability === 'performance_script'"
            type="success"
            :icon="Odometer"
            :loading="importingScript"
            :disabled="!finished || !output || isAdopted('automation_script')"
            @click="importToAutomation('performance')"
          >
            加入性能测试
          </el-button>
          <el-button
            v-if="capability === 'automation_script'"
            type="success"
            :icon="FolderAdd"
            :loading="importingScript"
            :disabled="!finished || !output || isAdopted('automation_script')"
            @click="importToAutomation(automationCategory)"
          >
            添加为{{ automationScriptButtonLabel }}
          </el-button>
        </div>

        <!-- 本次产出 -->
        <template v-if="outputTab === 'current'">
          <div v-if="running" class="cap-output__loading">
            <el-icon class="is-loading"><Loading /></el-icon>
            <span>{{ stopping ? '正在停止…' : '模型生成中…' }}</span>
          </div>

          <template v-if="!running">
            <div v-if="excelArtifact" class="cap-artifact">
              <el-icon :size="18" color="var(--el-color-success)"><Document /></el-icon>
              <div class="cap-artifact__body">
                <span class="cap-artifact__title">Excel 产出已生成</span>
                <span class="cap-artifact__meta">
                  {{ excelArtifact.filename }}
                  <template v-if="excelArtifact.count"> · {{ excelArtifact.count }} 条</template>
                </span>
              </div>
              <el-button type="success" size="small" :icon="Download" @click="downloadExcelArtifact">
                下载
              </el-button>
            </div>

            <!-- 所有能力默认看 markdown，JSON 类能力可在 markdown / JSON 间切换 -->
            <MarkdownView v-if="output && outputViewFormat === 'markdown'" :source="output" />
            <pre v-else-if="output" class="cap-output__json">{{ prettyJson }}</pre>
            <el-empty v-if="!output && !mindNodes.length" :description="emptyDescription" :image-size="80" />
          </template>

          <!-- 生成去重结论：参与判重的能力（含需求导入、测试点拆解）都在这里留痕 -->
          <div v-if="dedupInfo?.applicable" class="cap-dedup">
            <div class="cap-dedup__head">
              <span class="cap-dedup__title">生成去重</span>
              <el-tag size="small" effect="plain">{{ dedupInfo.modeLabel || dedupInfo.mode }}</el-tag>
              <el-tag v-if="dedupInfo.error" size="small" type="danger" effect="plain">判定失败</el-tag>
              <el-tag
                v-else-if="Number(dedupInfo.hitCount ?? 0) > 0"
                size="small"
                type="warning"
                effect="plain"
              >
                命中 {{ dedupInfo.hitCount }} {{ dedupInfo.unit || '条' }}
              </el-tag>
              <el-tag v-else size="small" type="success" effect="plain">未发现重复</el-tag>
              <span class="muted cap-dedup__hint">本地确定性计算 · 不烧模型额度</span>
            </div>
            <el-alert
              v-if="dedupInfo.error"
              type="error"
              show-icon
              :closable="false"
              :title="dedupInfo.error"
              class="cap-dedup__alert"
            />
            <div class="cap-dedup__metrics">
              <span class="muted">比对 <strong>{{ dedupInfo.compared ?? 0 }}</strong> 条</span>
              <span class="muted">基线 <strong>{{ dedupInfo.existingTotal ?? 0 }}</strong> 条</span>
              <span class="muted">疑似 <strong>{{ dedupInfo.suspectCount ?? 0 }}</strong></span>
              <span class="muted">摘除 <strong>{{ dedupInfo.droppedCount ?? 0 }}</strong></span>
            </div>
            <ul v-if="dedupInfo.notes?.length" class="cap-dedup__notes">
              <li v-for="(note, i) in dedupInfo.notes" :key="`dn-${i}`">{{ note }}</li>
            </ul>
            <el-table
              v-if="dedupInfo.items?.length"
              :data="dedupInfo.items"
              border
              size="small"
              max-height="240"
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
                  <el-tag size="small" :type="scope.row.dropped ? 'danger' : 'warning'" effect="plain">
                    {{ scope.row.dropped ? '已摘除' : '疑似重复' }}
                  </el-tag>
                </template>
              </el-table-column>
            </el-table>
          </div>

          <div v-if="refs.length" class="cap-refs">
            <span class="cap-refs__title">参考来源</span>
            <el-tag
              v-for="ref in refs"
              :key="ref.marker"
              class="cap-refs__item"
              type="info"
              effect="plain"
              @click="router.push(`/knowledge/${ref.articleId}`)"
            >
              [{{ ref.marker }}] {{ ref.title }}
            </el-tag>
          </div>
        </template>

        <!-- 历史产出：左侧列表 + 右侧原文 -->
        <div v-else class="cap-history">
          <div class="cap-history__side">
            <div v-if="history.length" class="cap-history__list">
              <button
                v-for="item in history"
                :key="item.id"
                type="button"
                class="cap-history__item"
                :class="{ 'is-active': historyDetail?.id === item.id }"
                @click="openHistory(item)"
              >
                <div class="cap-history__item-top">
                  <span class="cap-history__time">{{ dateTimeText(item.createdAt) }}</span>
                  <el-tag size="small" :type="reviewTagType(item)" effect="plain">
                    {{ reviewText(item) }}
                  </el-tag>
                </div>
                <div class="cap-history__summary">{{ item.summary || '（无摘要）' }}</div>
                <div class="cap-history__meta">
                  <span>{{ item.model || '本地规则' }}</span>
                  <span v-if="item.latencyMs">{{ item.latencyMs }} ms</span>
                </div>
              </button>
            </div>
            <el-empty
              v-else-if="!historyLoading"
              description="还没有历史产出，执行一次后会出现在这里"
              :image-size="64"
            />

            <el-pagination
              v-if="historyTotal > HISTORY_PAGE_SIZE"
              small
              layout="prev, pager, next"
              :total="historyTotal"
              :page-size="HISTORY_PAGE_SIZE"
              :current-page="historyPage"
              class="cap-history__pager"
              @current-change="loadHistory"
            />
          </div>

          <div class="cap-history__view">
            <template v-if="historyDetail">
              <div class="cap-history__view-head">
                <div class="cap-history__view-meta">
                  <el-tag size="small" type="warning" effect="plain">历史记录</el-tag>
                  <span class="muted">{{ dateTimeText(historyDetail.createdAt) }}</span>
                  <span v-if="historyDetail.model" class="muted">模型：{{ historyDetail.model }}</span>
                  <span v-if="historyDetail.latencyMs" class="muted">耗时 {{ historyDetail.latencyMs }} ms</span>
                </div>
                <div class="cap-history__view-actions">
                  <el-button link :icon="CopyDocument" @click="copyHistory">复制</el-button>
                  <el-button link :icon="Download" @click="downloadHistory">下载 Markdown</el-button>
                  <el-button
                    v-if="excelCapable"
                    link
                    :icon="Grid"
                    :loading="exportingExcel"
                    :disabled="!historyDetail?.outputText"
                    @click="exportHistoryExcel"
                  >
                    导出 Excel
                  </el-button>
                  <el-button
                    v-if="wordCapable"
                    link
                    :icon="Document"
                    :loading="exportingWord"
                    :disabled="!historyDetail?.outputText"
                    @click="exportHistoryWord"
                  >
                    导出 Word
                  </el-button>
                  <el-button
                    v-if="capability === 'testpoint_generation' && historyMindNodes.length"
                    link
                    :icon="Download"
                    :loading="exportingXmind"
                    @click="exportHistoryXmind"
                  >
                    导出 Xmind
                  </el-button>
                  <el-button link type="primary" @click="router.push(`/lab/records/${historyDetail.id}`)">
                    执行详情
                  </el-button>
                </div>
              </div>

              <MarkdownView
                v-if="historyDetail.outputText && !historyIsJson"
                :source="historyDetail.outputText"
              />
              <pre v-else-if="historyDetail.outputText" class="cap-output__json">{{ prettyHistoryJson }}</pre>
              <el-empty
                v-else
                description="这条记录没有保存产出原文（旧版本记录），可查看执行详情"
                :image-size="80"
              />
            </template>
            <el-empty v-else description="选择左侧一条历史产出查看原文" :image-size="80" />
          </div>
        </div>
      </div>
    </div>

    <el-drawer v-model="reasoningVisible" title="推理过程" size="40%">
      <pre class="cap-output__json">{{ reasoning }}</pre>
    </el-drawer>

    <el-dialog
      v-model="adoptAssetVisible"
      :title="`添加为${ASSET_LABEL[adoptAssetTarget]}`"
      width="520px"
    >
      <el-form label-width="80px">
        <el-form-item label="项目" required>
          <el-select v-model="adoptAssetForm.projectId" placeholder="选择项目">
            <el-option
              v-for="item in appStore.projects"
              :key="item.id"
              :label="item.name"
              :value="item.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item v-if="adoptAssetTarget !== 'regression'" label="版本">
          <el-select v-model="adoptAssetForm.versionId" placeholder="选择版本" clearable style="width: 100%">
            <el-option v-for="item in adoptVersionOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="标题" required>
          <el-input v-model="adoptAssetForm.title" maxlength="200" />
        </el-form-item>
      </el-form>
      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="产出正文会完整写入这条记录，可在对应列表继续编辑；导航栏会出现未读提醒"
      />
      <template #footer>
        <el-button @click="adoptAssetVisible = false">取消</el-button>
        <el-button type="primary" :loading="adoptingAsset" @click="confirmAdoptAsset">
          确认添加
        </el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="knowledgeVisible" title="加入知识库" width="560px">
      <el-form label-width="80px">
        <el-form-item label="标题" required>
          <el-input v-model="knowledgeForm.title" />
        </el-form-item>
        <el-form-item label="分类">
          <el-select v-model="knowledgeForm.category">
            <el-option
              v-for="item in categoryOptions"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="标签">
          <el-input v-model="knowledgeForm.tags" placeholder="逗号分隔" />
        </el-form-item>
      </el-form>
      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="保存后进入待审核池，审核通过才计入数字资产"
      />
      <template #footer>
        <el-button @click="knowledgeVisible = false">取消</el-button>
        <el-button type="primary" :loading="savingKnowledge" @click="confirmSaveKnowledge">保存</el-button>
      </template>
    </el-dialog>
    <el-dialog v-model="adoptVisible" title="采纳为测试用例" width="720px">
      <el-form label-width="80px">
        <el-form-item label="项目" required>
          <el-select v-model="adoptForm.projectId" placeholder="选择项目" @change="onAdoptProjectChange">
            <el-option v-for="item in appStore.projects" :key="item.id" :label="item.name" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="版本">
          <el-select v-model="adoptForm.versionId" placeholder="选择版本（可选）" clearable filterable>
            <el-option v-for="item in adoptCaseVersionOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="需求">
          <el-select v-model="adoptForm.requirementId" placeholder="选择需求（可选）" clearable filterable>
            <el-option v-for="item in requirementOptions" :key="item.id" :label="item.title" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="功能点">
          <el-select v-model="adoptForm.moduleId" placeholder="选择功能点（可选）" clearable filterable>
            <el-option v-for="item in adoptModuleOptions" :key="item.id" :label="item.path" :value="item.id" />
          </el-select>
        </el-form-item>
      </el-form>
      <div v-if="adoptDedupText" class="adopt-dedup">
        <span class="adopt-dedup__text">
          {{ adoptDedupText }}；疑似重复 {{ adoptSuspectRows.length }} 条已默认不勾选，
          确认过确实不是重复可以再一键恢复。
        </span>
        <el-button
          v-if="adoptSuspectRows.length"
          size="small"
          :type="adoptSuspectsRestored ? 'default' : 'warning'"
          @click="toggleAdoptSuspects"
        >
          {{ adoptSuspectsRestored ? '取消勾选疑似重复' : `一键恢复 ${adoptSuspectRows.length} 条` }}
        </el-button>
      </div>
      <el-table
        ref="adoptTable"
        :data="adoptRows"
        size="small"
        border
        max-height="320"
        @selection-change="onAdoptSelectionChange"
      >
        <el-table-column type="selection" width="42" />
        <el-table-column label="用例标题" min-width="240" show-overflow-tooltip>
          <template #default="scope">
            <span class="adopt-dup-title">
              <span>{{ scope.row.title }}</span>
              <el-tooltip
                v-if="scope.row.dupHit"
                :content="dupHitTip(scope.row.dupHit)"
                placement="top"
              >
                <el-tag size="small" type="warning" effect="plain">疑似重复</el-tag>
              </el-tooltip>
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="caseType" label="类型" width="100" />
        <el-table-column prop="priority" label="优先级" width="90" />
        <el-table-column label="步骤数" width="80" align="right">
          <template #default="scope">{{ scope.row.steps?.length ?? 0 }}</template>
        </el-table-column>
      </el-table>
      <el-alert
        v-if="adoptRows.length"
        type="warning"
        :closable="false"
        show-icon
        class="adopt-alert"
        :title="`AI 生成的用例需人工复核后再执行；本次已勾选 ${adoptSelection.length} 条，采纳后状态为「未执行」`"
      />
      <el-empty v-if="!adoptRows.length" description="产出不是用例 JSON 数组，无法自动采纳" :image-size="80" />
      <template #footer>
        <el-button @click="adoptVisible = false">取消</el-button>
        <el-button
          type="primary"
          :loading="adopting"
          :disabled="!adoptSelection.length"
          @click="confirmAdopt"
        >
          采纳 {{ adoptSelection.length }} 条
        </el-button>
      </template>
    </el-dialog>
    <el-dialog v-model="reportAdoptVisible" title="采纳为测试报告" width="560px">
      <el-form label-width="90px">
        <el-form-item label="项目" required>
          <el-select v-model="reportForm.projectId" placeholder="选择项目" @change="onReportProjectChange">
            <el-option v-for="item in appStore.projects" :key="item.id" :label="item.name" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="版本">
          <el-select v-model="reportForm.versionId" placeholder="选择版本（可选）" clearable filterable>
            <el-option v-for="item in reportVersionOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="标题" required>
          <el-input v-model="reportForm.title" />
        </el-form-item>
        <el-form-item label="报告类型">
          <el-select v-model="reportForm.reportType">
            <el-option
              v-for="item in reportTypeOptions"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="统计周期">
          <el-date-picker
            v-model="reportPeriod"
            type="daterange"
            value-format="YYYY-MM-DD"
            start-placeholder="开始"
            end-placeholder="结束"
          />
        </el-form-item>
      </el-form>
      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="AI 产出的二级标题会拆成报告章节；采纳后为草稿，发布前请人工复核"
      />
      <template #footer>
        <el-button @click="reportAdoptVisible = false">取消</el-button>
        <el-button type="primary" :loading="reportAdopting" @click="confirmAdoptReport">采纳</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="maskPreviewVisible"
      title="数据脱敏检查"
      width="480px"
      :close-on-click-modal="false"
      @closed="finishMaskPreview"
    >
      <div v-loading="maskPreviewLoading">
        <template v-if="maskPreview">
          <el-alert
            v-if="maskPreview.count > 0"
            type="warning"
            :closable="false"
            show-icon
            :title="`识别到 ${maskPreview.count} 处敏感信息，发送前会替换成占位文本`"
          />
          <el-alert
            v-else
            type="success"
            :closable="false"
            show-icon
            title="未识别到手机号、身份证、邮箱、银行卡号、API Key 或账号口令"
          />
          <div v-if="maskPreview.types.length" class="mask-preview">
            <div v-for="item in maskPreview.types" :key="item.code" class="mask-preview__row">
              <span>{{ item.label }}</span>
              <span class="muted">{{ item.count }} 处</span>
            </div>
          </div>
          <p class="muted mask-preview__note">
            只检查本次填写的内容；系统提示词与知识检索结果在发送前同样会自动脱敏。关闭本窗口会回到外发确认框。
          </p>
        </template>
      </div>
      <template #footer>
        <el-button type="primary" @click="maskPreviewVisible = false">知道了</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onActivated, onDeactivated, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { UploadRequestOptions } from 'element-plus'
import {
  Back,
  CircleClose,
  Collection,
  CopyDocument,
  Document,
  DataLine,
  DocumentAdd,
  Download,
  FolderAdd,
  Grid,
  Loading,
  Odometer,
  Picture,
  Promotion,
  Refresh,
  Select,
  Upload,
  Warning,
} from '@element-plus/icons-vue'
import MarkdownView from '@/components/MarkdownView.vue'
import ProjectSwitcher from '@/components/ProjectSwitcher.vue'
import PromptOptimizer from '@/components/PromptOptimizer.vue'
import TestDataFilesPanel from './TestDataFilesPanel.vue'
import TestDataSamplesPanel from './TestDataSamplesPanel.vue'
import TestDataPoolPanel from './TestDataPoolPanel.vue'
import { aiApi, automationApi, caseApi, knowledgeApi, labApi, moduleApi, projectVersionApi, recordApi, reportApi, requirementApi, sqlScriptApi, templateApi } from '@/api'
import { streamPost, type DegradeInfo } from '@/api/stream'
import type {
  AdoptCaseItem,
  AiRecord,
  DocTemplate,
  DocumentAttachment,
  ImageAttachment,
  KnowledgeRef,
  LabDedupConclusion,
  LabDedupHit,
  MaskInfo,
  MindNode,
  ModuleOption,
  Requirement,
} from '@/api/types'
import { useAppStore } from '@/stores/app'
import { useAiGuardStore } from '@/stores/aiGuard'
import { useBadgeStore } from '@/stores/badges'
import { DEFAULT_KNOWLEDGE_CATEGORY, useKnowledgeCategoryStore } from '@/stores/knowledgeCategory'
import { useLabStore } from '@/stores/lab'
import { textareaHint } from '@/utils/inputHints'
import { dateTimeText } from '@/utils/format'
import { CAPABILITY_FORMS, optionPromptText, primaryFieldOf, visibleFields, visibleOptions } from './capabilityForms'
import { parseCaseArray, parseStructured, unwrapRecords } from '@/utils/casePayload'
import { testpointToMindNodes } from './mindmap'

const route = useRoute()
const router = useRouter()
const labStore = useLabStore()
const appStore = useAppStore()
const categoryStore = useKnowledgeCategoryStore()
const badgeStore = useBadgeStore()
const aiGuard = useAiGuardStore()

const capability = computed(() => String(route.params.capability ?? ''))
const spec = computed(
  () =>
    labStore.allCapabilities.find((item) => item.code === capability.value) ??
    labStore.capabilities.find((item) => item.code === capability.value) ??
    null,
)
const fields = computed(() => visibleFields(capability.value, values))
const moduleOptions = computed(() => labStore.moduleOptions)
const primaryField = computed(() => primaryFieldOf(capability.value))
/** 文件分支不经过模型，副标题要说清是本机构造，否则用户会以为在等 AI 产出。 */
const capSubDesc = computed(() =>
  dataMode.value === 'files'
    ? '按格式、大小与命名规则在本机批量生成测试文件，不联网、不经过大模型'
    : dataMode.value === 'samples'
      ? '导入生产样本后按字段规则在本机脱敏，只落脱敏副本；样本与方案都归当前项目'
      : dataMode.value === 'pool'
        ? '按项目维护可被多条用例 / 场景共享的数据集，引用写法 pool:名称，改池即改全部引用'
        : (spec.value?.promptDescription || spec.value?.goal || ''),
)

const values = reactive<Record<string, string>>({})
/** 多选字段的选中项，单独存一份数组，提交时再拼成字符串。 */
const multiValues = reactive<Record<string, string[]>>({})
/** 单选与多选取值合并成联动判断的上下文，候选项的 showFor 要按平台数组收窄。 */
const formContext = computed<Record<string, string | string[]>>(() => ({ ...values, ...multiValues }))
const moduleId = ref<number | null>(null)
/** 本次产出归属的项目版本；采纳为需求/缺陷/用例/报告时自动带上。 */
const versionId = ref<number | null>(null)
const versionOptions = ref<Array<{ label: string; value: number }>>([])
/** 测试数据生成的三条路径：SQL 造数走大模型，文件走本机构造，样本走本地脱敏。 */
const dataMode = ref<'sql' | 'files' | 'samples' | 'pool'>('sql')

const running = ref(false)
/** 本次执行是否由用户主动停止：停止后再收到错误帧不该当成失败弹红条。 */
const cancelled = ref(false)
const stopping = ref(false)
let streamAbort: AbortController | null = null
let activeTaskId: number | null = null
/** 执行代际：换能力 / 重新执行时 +1，旧流迟到的帧按代际丢弃，不污染新一轮产出。 */
let runSeq = 0
/** 历史详情请求代际：连续点两条历史时，慢的那条响应回来不能覆盖后点的。 */
let historySeq = 0
const output = ref('')
const loadedRecordId = ref<number | null>(null)
const reasoning = ref('')
const reasoningVisible = ref(false)
const model = ref('')
const latencyMs = ref(0)
const egressWarning = ref('')
const reviewRequired = ref(false)
/** 回落帧没带回落库记录时的标记：复核状态未知按强制人审处理（宁可多审，不可漏审）。 */
const reviewUnknown = ref(false)
/** 本次产出已采纳过的资产类别：按钮直接禁用，后端 claim_adoption 幂等兜底双保险。 */
const adoptedTargets = ref<string[]>([])
/** 已采纳类别的摘要文案，产出区头部一次性展示（如「用例 × 5、需求」）。 */
const adoptedSummaries = ref<string[]>([])
const adoptedSummary = computed(() => adoptedSummaries.value.join('、'))
const refs = ref<KnowledgeRef[]>([])
const maskInfo = ref<MaskInfo | null>(null)
/** GAP-29：本次产出的去重结论，由 done 帧带回；换产出必须跟着重置，否则旧判定会勾新行。 */
const dedupInfo = ref<LabDedupConclusion | null>(null)
const maskNotice = computed(() => {
  const info = maskInfo.value
  if (!info?.applied || !info.count) {
    return ''
  }
  return `已自动脱敏 ${info.count} 处：${info.types.map((item) => `${item.label}×${item.count}`).join('、')}`
})
const parsing = ref(false)
/** 本次执行是否已正常收尾；流式过程中产出可能还是半个 JSON，不允许采纳。 */
const finished = ref(false)
/** xmind 解析出来的树，用于脑图展示与按节点生成用例。 */
const xmindTree = ref<MindNode[]>([])

/* ---- 产出物模板 ---- */

/** 能力 → 可用的模板类别；空表示该能力不支持模板。 */
const TEMPLATE_KIND: Record<string, 'case' | 'report' | 'mindmap'> = {
  case_generation: 'case',
  xmind_to_case: 'case',
  api_test_design: 'case',
  report_generation: 'report',
  testpoint_generation: 'mindmap',
}

/** 支持导出 Excel 的能力。 */
const EXCEL_CAPABILITIES = ['case_generation', 'xmind_to_case', 'api_test_design']
/** 支持导出 Word 的能力：用例类 + 报告。 */
const WORD_CAPABILITIES = [...EXCEL_CAPABILITIES, 'report_generation']

const templateKind = computed(() => TEMPLATE_KIND[capability.value] ?? '')
const excelCapable = computed(() => EXCEL_CAPABILITIES.includes(capability.value))
const wordCapable = computed(() => WORD_CAPABILITIES.includes(capability.value))

/**
 * 产出是否不完整：用户主动停止（cancelled）且流没有正常收尾（finished）。
 * 有产出才算「截断」——停在首个增量前的空产出不需要告警。
 */
const interrupted = computed(
  () => cancelled.value && !finished.value && Boolean(output.value.trim()),
)

/** 产出区顶部的问题告警：截断优先于 JSON 判型失败；空串表示没有需要打扰用户的问题。 */
const outputIssue = computed<'' | 'interrupted' | 'invalid_json'>(() => {
  if (interrupted.value) {
    return 'interrupted'
  }
  // 只对「可采纳为用例」的能力做 JSON 判型：报告/分析类产出本来就是 Markdown
  if (
    finished.value &&
    excelCapable.value &&
    output.value.trim() &&
    !parseCaseArray(output.value).length
  ) {
    return 'invalid_json'
  }
  return ''
})

const useTemplate = ref(false)
const templateId = ref<number | null>(null)
const templateOptions = ref<DocTemplate[]>([])
const templateLoading = ref(false)

async function loadTemplateOptions(): Promise<void> {
  if (!templateKind.value) {
    return
  }
  templateLoading.value = true
  try {
    const result = await templateApi.options(templateKind.value)
    templateOptions.value = result.list
    if (!result.list.length) {
      ElMessage.warning('还没有该类型的测试文档模板，请先到「设置 → 测试文档模板」新增')
      useTemplate.value = false
      templateId.value = null
      return
    }
    const stillExists = result.list.some((item) => item.id === templateId.value)
    if (!stillExists) {
      const preferred = result.list.find((item) => item.isDefault) ?? result.list[0]
      templateId.value = preferred.id
    }
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载产出物模板失败')
  } finally {
    templateLoading.value = false
  }
}

function onTemplateToggle(value: string | number | boolean): void {
  if (value) {
    void loadTemplateOptions()
  } else {
    templateId.value = null
  }
}

/* ---- Excel 导出 ---- */

interface ExcelArtifact {
  blob: Blob
  filename: string
  count: number | null
}

/** 本次执行生成的 Excel 产出；执行成功后自动生成，产出面板里直接可下载。 */
const excelArtifact = ref<ExcelArtifact | null>(null)
const exportingExcel = ref(false)

async function buildExcelArtifact(quiet: boolean, text?: string): Promise<ExcelArtifact | null> {
  const source = text ?? output.value
  if (!excelCapable.value || !source.trim()) {
    return null
  }
  exportingExcel.value = true
  try {
    const result = await labApi.exportOutput({
      capability: capability.value,
      output: source,
      templateId: useTemplate.value && templateId.value ? templateId.value : undefined,
    })
    return {
      blob: result.blob,
      filename: result.filename || `${capability.value}.xlsx`,
      count: result.count,
    }
  } catch (err) {
    if (!quiet) {
      ElMessage.error(err instanceof Error ? err.message : '导出失败')
    }
    return null
  } finally {
    exportingExcel.value = false
  }
}

function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  // 文件名兜底：后端没回传文件名时给个默认名，避免浏览器用一串 GUID 命名、
  // 且文件没有扩展名导致双击打不开。
  link.download = filename || '导出文件'
  link.click()
  URL.revokeObjectURL(url)
}

/** 手动导出：生成（或复用）Excel 后立即下载。 */
async function exportExcel(): Promise<void> {
  if (!output.value.trim()) {
    ElMessage.warning('暂无产出')
    return
  }
  const artifact = await buildExcelArtifact(false)
  if (!artifact) {
    return
  }
  excelArtifact.value = artifact
  saveBlob(artifact.blob, artifact.filename)
  ElMessage.success('已导出 Excel')
}

/** 执行成功后静默生成 Excel 产出，成品直接挂在产出面板上。 */
async function prepareExcelArtifact(): Promise<void> {
  if (!excelCapable.value) {
    return
  }
  excelArtifact.value = await buildExcelArtifact(true)
}

const exportingWord = ref(false)

/** Word 产出：按需生成并立即下载。text 可传历史产出的原文。 */
async function exportWord(text?: string): Promise<void> {
  const source = text ?? output.value
  if (!source.trim()) {
    ElMessage.warning('暂无产出')
    return
  }
  exportingWord.value = true
  try {
    const result = await labApi.exportOutput({
      capability: capability.value,
      output: source,
      templateId: useTemplate.value && templateId.value ? templateId.value : undefined,
      format: 'docx',
    })
    saveBlob(result.blob, result.filename || `${capability.value}.docx`)
    ElMessage.success('已导出 Word')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '导出失败')
  } finally {
    exportingWord.value = false
  }
}

const exportingXmind = ref(false)

/** 测试点大纲导出成 .xmind：把解析好的测试点树回传后端生成文件。 */
async function exportXmind(): Promise<void> {
  if (!mindNodes.value.length) {
    ElMessage.warning('暂无测试点可导出')
    return
  }
  exportingXmind.value = true
  try {
    const nodes = toXmindNodes(mindNodes.value)
    const title = (spec.value?.label || capability.value || '测试点脑图').trim() || '测试点脑图'
    const result = await labApi.exportXmind({ title, nodes })
    saveBlob(result.blob, result.filename || `${title}.xmind`)
    ElMessage.success('已导出 Xmind')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '导出失败')
  } finally {
    exportingXmind.value = false
  }
}

/** 把 MindNode 树转成后端 xmind_writer 认的 {title, children[]} 结构。 */
function toXmindNodes(nodes: MindNode[]): Array<Record<string, unknown>> {
  return nodes.map((node) => ({
    title: node.title,
    children: toXmindNodes(node.children ?? []),
  }))
}

function downloadExcelArtifact(): void {
  const artifact = excelArtifact.value
  if (artifact) {
    saveBlob(artifact.blob, artifact.filename)
  }
}

/* ---- 一键添加到资产 ---- */

type AssetTarget = 'requirement' | 'bug' | 'regression' | 'sql'

const ASSET_LABEL: Record<AssetTarget, string> = {
  requirement: '需求',
  bug: '缺陷',
  regression: '回归清单',
  sql: 'SQL 分析',
}

const adoptAssetVisible = ref(false)
const adoptAssetTarget = ref<AssetTarget>('requirement')
const adoptingAsset = ref(false)
const adoptAssetForm = reactive({
  projectId: null as number | null,
  versionId: null as number | null,
  title: '',
})
/** 采纳弹窗内版本下拉跟随弹窗中选的项目。 */
const adoptVersionOptions = ref<Array<{ label: string; value: number }>>([])
const adoptVersionProjectId = ref<number | null>(null)
/** 左侧选定的版本，作为弹窗里版本的默认值。 */
const adoptVersionDefault = ref<number | null>(null)

watch(() => adoptAssetForm.projectId, async (pid) => {
  adoptAssetForm.versionId = null
  if (!pid) {
    adoptVersionOptions.value = []
    adoptVersionProjectId.value = null
    return
  }
  adoptVersionProjectId.value = pid
  try {
    const result = await projectVersionApi.list(pid)
    if (adoptVersionProjectId.value === pid) {
      adoptVersionOptions.value = result.list.map((v) => ({
        label: v.versionCode,
        value: v.id as number,
      }))
      if (adoptVersionOptions.value.some((v) => v.value === adoptVersionDefault.value)) {
        adoptAssetForm.versionId = adoptVersionDefault.value
      }
    }
  } catch {
    adoptVersionOptions.value = []
  }
})

/** 默认标题取产出第一行有效内容，去掉 Markdown 标题符号。 */
function defaultAssetTitle(): string {
  const first = output.value
    .split('\n')
    .map((line) => line.trim().replace(/^#+\s*/, ''))
    .find((line) => Boolean(line))
  return (first || spec.value?.label || capability.value).slice(0, 60)
}

function openAdoptAsset(target: AssetTarget): void {
  if (!output.value.trim()) {
    ElMessage.warning('暂无产出')
    return
  }
  adoptAssetTarget.value = target
  adoptVersionDefault.value = versionId.value
  adoptAssetForm.projectId = appStore.currentProjectId
  adoptAssetForm.versionId = versionId.value
  adoptAssetForm.title = defaultAssetTitle()
  adoptAssetVisible.value = true
}

async function confirmAdoptAsset(): Promise<void> {
  if (!adoptAssetForm.projectId) {
    ElMessage.warning('请先选择项目')
    return
  }
  if (!adoptAssetForm.title.trim()) {
    ElMessage.warning('请填写标题')
    return
  }
  adoptingAsset.value = true
  try {
    const result = await labApi.adoptOutput({
      capability: capability.value,
      output: output.value,
      target: adoptAssetTarget.value,
      projectId: adoptAssetForm.projectId,
      title: adoptAssetForm.title.trim(),
      moduleId: moduleId.value ?? undefined,
      versionId: adoptAssetForm.versionId ?? undefined,
      recordId: loadedRecordId.value ?? undefined,
    })
    ElMessage.success(`已添加到${ASSET_LABEL[adoptAssetTarget.value]}：${result.title}`)
    markAdopted(adoptAssetTarget.value, ASSET_LABEL[adoptAssetTarget.value])
    adoptAssetVisible.value = false
    await badgeStore.load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '添加失败')
  } finally {
    adoptingAsset.value = false
  }
}

/* ---- 历史产出 ---- */

/** 右侧面板的两个页签：本次执行结果 / 该能力的历史执行记录。 */
const outputTab = ref<'current' | 'history'>('current')
const HISTORY_PAGE_SIZE = 10

const history = ref<AiRecord[]>([])
const historyTotal = ref(0)
const historyPage = ref(1)
const historyLoading = ref(false)
const historyDetail = ref<AiRecord | null>(null)

/** 本次还没产出时，引导用户去看已有的历史记录。 */
const emptyDescription = computed(() =>
  cancelled.value
    ? '本次执行已取消，可重新执行'
    : historyTotal.value > 0
      ? `尚无产出，可切换到「历史产出」查看 ${historyTotal.value} 条记录`
      : '尚无产出',
)

const historyIsJson = computed(() => {
  const text = historyDetail.value?.outputText ?? ''
  if (!text.trim()) {
    return false
  }
  try {
    JSON.parse(text)
    return true
  } catch {
    return false
  }
})

const prettyHistoryJson = computed(() => {
  try {
    return JSON.stringify(JSON.parse(historyDetail.value?.outputText ?? ''), null, 2)
  } catch {
    return historyDetail.value?.outputText ?? ''
  }
})

/** 只按能力过滤，不带项目条件：同一能力在不同项目下的产出都值得回看。 */
async function loadHistory(page = 1): Promise<void> {
  historyLoading.value = true
  try {
    const result = await recordApi.list({
      capability: capability.value,
      pageNum: page,
      pageSize: HISTORY_PAGE_SIZE,
    })
    history.value = result.list
    historyTotal.value = result.total
    historyPage.value = page
    if (historyDetail.value && !result.list.some((item) => item.id === historyDetail.value?.id)) {
      historyDetail.value = null
    }
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载历史产出失败')
  } finally {
    historyLoading.value = false
  }
}

/**
 * 生成完成后的历史刷新：用户在第 1 页就原地刷最新列表；
 * 翻在更后面的页时只同步总数，不拽走列表页码，也不清空正在看的详情。
 */
async function loadHistoryQuietly(): Promise<void> {
  if (historyPage.value <= 1) {
    await loadHistory(1)
    return
  }
  try {
    const result = await recordApi.list({
      capability: capability.value,
      pageNum: 1,
      pageSize: 1,
    })
    historyTotal.value = result.total
  } catch {
    // 静默失败：总数刷新不打扰用户
  }
}

async function openHistory(item: AiRecord): Promise<void> {
  const mySeq = ++historySeq
  try {
    const detail = await recordApi.get(Number(item.id))
    // 请求期间用户又点了另一条：慢响应直接丢弃，不覆盖后点的那条
    if (mySeq === historySeq) {
      historyDetail.value = detail
    }
  } catch (err) {
    if (mySeq === historySeq) {
      ElMessage.error(err instanceof Error ? err.message : '加载历史产出详情失败')
    }
  }
}

function copyHistory(): void {
  const text = historyDetail.value?.outputText ?? ''
  if (!text) {
    ElMessage.warning('这条记录没有保存产出原文')
    return
  }
  void navigator.clipboard.writeText(text).then(
    () => ElMessage.success('已复制到剪贴板'),
    () => ElMessage.error('复制失败，请手动选择文本'),
  )
}

function downloadHistory(): void {
  const text = historyDetail.value?.outputText ?? ''
  if (!text) {
    ElMessage.warning('这条记录没有保存产出原文')
    return
  }
  const stamp = (historyDetail.value?.createdAt ?? '').replace(/[:.]/g, '-').slice(0, 19)
  downloadText(text, `${capability.value}-${stamp || 'history'}.md`)
}

/** 历史产出导出 Excel。 */
async function exportHistoryExcel(): Promise<void> {
  const text = historyDetail.value?.outputText ?? ''
  if (!text.trim()) {
    ElMessage.warning('这条记录没有保存产出原文')
    return
  }
  const artifact = await buildExcelArtifact(false, text)
  if (artifact) {
    saveBlob(artifact.blob, artifact.filename)
    ElMessage.success('已导出 Excel')
  }
}

/** 历史产出导出 Word。 */
async function exportHistoryWord(): Promise<void> {
  const text = historyDetail.value?.outputText ?? ''
  if (!text.trim()) {
    ElMessage.warning('这条记录没有保存产出原文')
    return
  }
  await exportWord(text)
}

/** 历史产出导出 Xmind（仅测试点能力）。 */
async function exportHistoryXmind(): Promise<void> {
  const text = historyDetail.value?.outputText ?? ''
  if (!text.trim()) {
    ElMessage.warning('这条记录没有保存产出原文')
    return
  }
  try {
    const nodes = testpointToMindNodes(JSON.parse(text))
    if (!nodes.length) {
      ElMessage.warning('历史产出里没有解析到测试点')
      return
    }
    exportingXmind.value = true
    const xmindData = toXmindNodes(nodes)
    const title = (spec.value?.label || capability.value || '测试点脑图').trim() || '测试点脑图'
    const result = await labApi.exportXmind({ title, nodes: xmindData })
    saveBlob(result.blob, result.filename || `${title}.xmind`)
    ElMessage.success('已导出 Xmind')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '导出失败')
  } finally {
    exportingXmind.value = false
  }
}

/** 历史产出解析出的测试点树（供导出 Xmind 用）。 */
const historyMindNodes = computed<MindNode[]>(() => {
  if (capability.value !== 'testpoint_generation' || !historyDetail.value?.outputText) {
    return []
  }
  try {
    return testpointToMindNodes(JSON.parse(historyDetail.value.outputText))
  } catch {
    return []
  }
})

function reviewText(row: AiRecord): string {
  if (row.reviewStatus === 'approved') return '已采纳'
  if (row.reviewStatus === 'rejected') return '已驳回'
  return row.reviewRequired ? '待复核' : '无需复核'
}

function reviewTagType(row: AiRecord): 'success' | 'danger' | 'warning' | 'info' {
  if (row.reviewStatus === 'approved') return 'success'
  if (row.reviewStatus === 'rejected') return 'danger'
  return row.reviewRequired ? 'warning' : 'info'
}

watch(outputTab, (tab) => {
  // 每次切到历史页签都重新拉一次：别的会话/顺序执行也会往同一能力写记录
  if (tab === 'history') {
    void loadHistory(historyPage.value)
  }
})

/** 产出展示格式：所有能力默认看 markdown，可切 JSON 看结构化原文。 */
const outputViewFormat = ref<'markdown' | 'json'>('markdown')

/**
 * 可选变量以提示词模板的 optional 声明为准（后端会填「（未提供）」占位），
 * 所以表单不再强制填写，避免提示词里明明写了可选还卡住用户。
 */
function isOptionalVariable(name: string): boolean {
  return (spec.value?.optionalVariables ?? []).includes(name)
}

const prettyJson = computed(() => {
  try {
    return JSON.stringify(JSON.parse(output.value), null, 2)
  } catch {
    return output.value
  }
})

/** 脑图数据：测试点能力取模型 JSON，xmind 能力取解析出来的树。 */
const mindTree = computed<MindNode[]>(() => {
  if (capability.value === 'xmind_to_case') {
    return xmindTree.value
  }
  if (!spec.value?.mindmap || !output.value) {
    return []
  }
  try {
    return testpointToMindNodes(JSON.parse(output.value))
  } catch {
    return []
  }
})
const mindNodes = computed<MindNode[]>(() => mindTree.value)

/** 分类清单来自 store：内置中文分类 + 自定义分类。 */
const categoryOptions = computed(() => categoryStore.options)

/** 可导入的文档格式。 */
const DOC_ACCEPT = '.docx,.doc,.xlsx,.xlsm,.csv,.md,.markdown,.txt,.log,.json,.html,.htm,.pdf'

/** 可贴入的图片格式：只列本机确实能解码的格式。 */
const IMAGE_ACCEPT =
  '.jpg,.jpeg,.png,.apng,.gif,.svg,.webp,.bmp,.tif,.tiff,.psd,.heif,.heic,.avif'

const importing = ref(false)
const uploadingImage = ref(false)
/** 已导入的文档（文本已并入输入框，这里只留个名单）。 */
const documents = ref<DocumentAttachment[]>([])
/** 已去水印的图片，随执行请求一起发给模型。 */
const images = ref<ImageAttachment[]>([])

async function uploadDocumentFile(options: UploadRequestOptions): Promise<void> {
  importing.value = true
  try {
    const form = new FormData()
    form.append('file', options.file)
    const result = await labApi.uploadDocument(form)
    documents.value = [...documents.value, result]
    const target = primaryField.value
    if (target) {
      const current = values[target] ?? ''
      values[target] = current ? `${current}\n\n${result.text}` : result.text
    }
    if (result.truncated) {
      ElMessage.warning(`文档过长，已截取前 ${result.chars} 字`)
    } else {
      ElMessage.success(`已导入《${result.fileName}》${result.chars} 字`)
    }
    if (result.note) {
      ElMessage.info(result.note)
    }
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '文档导入失败')
  } finally {
    importing.value = false
  }
}

async function uploadImageFile(options: UploadRequestOptions): Promise<void> {
  uploadingImage.value = true
  try {
    const form = new FormData()
    form.append('file', options.file)
    const result = await labApi.uploadImage(form)
    images.value = [...images.value, result]
    ElMessage.success(result.watermarkApplied ? '图片已去水印' : result.note || '图片已处理')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '图片处理失败')
  } finally {
    uploadingImage.value = false
  }
}

/** 粘贴图片：从剪贴板里取第一张图片，先去水印再贴入。 */
async function onPaste(event: ClipboardEvent): Promise<void> {
  const items = event.clipboardData?.items
  if (!items) {
    return
  }
  for (const item of Array.from(items)) {
    if (item.kind !== 'file' || !item.type.startsWith('image/')) {
      continue
    }
    const file = item.getAsFile()
    if (!file) {
      continue
    }
    event.preventDefault()
    uploadingImage.value = true
    try {
      const dataUrl = await readAsDataUrl(file)
      const result = await labApi.uploadImageDataUrl(dataUrl)
      images.value = [...images.value, result]
      ElMessage.success(result.watermarkApplied ? '图片已去水印' : result.note || '图片已处理')
    } catch (err) {
      ElMessage.error(err instanceof Error ? err.message : '粘贴图片失败')
    } finally {
      uploadingImage.value = false
    }
    return
  }
}

function readAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result ?? ''))
    reader.onerror = () => reject(new Error('读取剪贴板图片失败'))
    reader.readAsDataURL(file)
  })
}

async function removeImage(attachmentId: string): Promise<void> {
  images.value = images.value.filter((item) => item.attachmentId !== attachmentId)
  try {
    await labApi.deleteAttachment(attachmentId)
  } catch {
    // 附件删不掉不影响本次执行，忽略即可
  }
}

function resetValues(): void {
  Object.keys(values).forEach((key) => delete values[key])
  Object.keys(multiValues).forEach((key) => delete multiValues[key])
  const allFields = CAPABILITY_FORMS[capability.value] ?? []
  allFields.forEach((field) => {
    values[field.name] = field.defaultValue ?? ''
    if (field.type === 'multiselect') {
      multiValues[field.name] = []
    }
  })
  // 目标类型与框架联动：默认框架若不适用于当前目标类型，落到第一个可用项
  syncFrameworkOptions()
  const preset = String(route.query.text ?? '')
  if (preset && primaryField.value) {
    values[primaryField.value] = preset
  }
  const moduleQuery = Number(route.query.moduleId ?? 0)
  moduleId.value = moduleQuery > 0 ? moduleQuery : null
  const mode = route.query.mode
  dataMode.value = mode === 'files' ? 'files' : mode === 'samples' ? 'samples'
    : mode === 'pool' ? 'pool' : 'sql'
  if (moduleId.value) {
    labStore.currentModuleId = moduleId.value
  }
  syncModulePath()
}

/** 框架候选项随目标类型联动，当前选中的框架不再可选时自动换成第一个可用项。 */
function syncFrameworkOptions(): void {
  const frameworkField = (CAPABILITY_FORMS[capability.value] ?? []).find(
    (field) => field.name === 'framework',
  )
  if (!frameworkField) {
    return
  }
  const allowed = visibleOptions(frameworkField, formContext.value).map((item) => item.value)
  if (!allowed.length) {
    return
  }
  const current = values.framework ?? ''
  if (!allowed.includes(current)) {
    values.framework = allowed[0]
  }
}

/**
 * 选了功能点后，把功能点路径带进「可能归属的模块」这类字段，
 * 免得用户再手抄一遍路径。
 */
function syncModulePath(): void {
  if (!fields.value.some((field) => field.name === 'modulePath')) {
    return
  }
  const path = moduleOptions.value.find((item) => item.id === moduleId.value)?.path ?? ''
  if (path) {
    values.modulePath = path
  }
}

async function uploadXmind(options: UploadRequestOptions): Promise<void> {
  const form = new FormData()
  form.append('file', options.file)
  parsing.value = true
  try {
    const result = await labApi.parseXmind(form)
    xmindTree.value = result.tree
    values.xmindOutline = result.outlineText
    ElMessage.success('已解析 .xmind 大纲')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '解析失败')
  } finally {
    parsing.value = false
  }
}

async function parseOutlineText(): Promise<void> {
  const text = values.xmindOutline ?? ''
  if (!text.trim()) {
    ElMessage.warning('请先粘贴大纲文本')
    return
  }
  parsing.value = true
  try {
    const result = await labApi.parseOutline(text)
    xmindTree.value = result.tree
    ElMessage.success('已解析大纲')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '解析失败')
  } finally {
    parsing.value = false
  }
}

function onDegrade(info: DegradeInfo): void {
  ElMessage({ type: 'warning', message: info.message, duration: 3000, showClose: false })
}

/* ---- 外发前的站内脱敏检查 ---- */

const maskPreviewVisible = ref(false)
const maskPreviewLoading = ref(false)
const maskPreview = ref<MaskInfo | null>(null)
let maskPreviewResolve: (() => void) | null = null

/**
 * 打开脱敏预览；返回的 Promise 在窗口关闭后 resolve，
 * 让外发确认框回到「已确认数据脱敏 / 先检查」的二选一。
 */
async function openMaskPreview(): Promise<void> {
  // 先挂上关闭回调再发请求：用户可能在请求返回前就关掉窗口
  const closed = new Promise<void>((resolve) => {
    maskPreviewResolve = resolve
  })
  maskPreviewVisible.value = true
  maskPreviewLoading.value = true
  maskPreview.value = null
  try {
    maskPreview.value = await aiApi.maskPreview(JSON.stringify(buildVariables(), null, 2))
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '脱敏检查失败')
  } finally {
    maskPreviewLoading.value = false
  }
  await closed
}

function finishMaskPreview(): void {
  maskPreviewResolve?.()
  maskPreviewResolve = null
}

/** 后端校验失败会带英文变量名与提示词编码，展示前换成中文。 */
function localizedError(message: string): string {
  let text = message
  ;(CAPABILITY_FORMS[capability.value] ?? []).forEach((field) => {
    text = text.split(field.name).join(field.label)
  })
  return text.replace(/^提示词\s+\S+\s+缺少变量：/, '缺少必填输入：')
}

async function run(): Promise<void> {
  const missing = fields.value
    .filter((field) => {
      if (field.type === 'multiselect') {
        return !(multiValues[field.name]?.length ?? 0) && !isOptionalVariable(field.name)
      }
      return !values[field.name]?.trim() && !isOptionalVariable(field.name)
    })
    .map((field) => field.label)
  if (missing.length) {
    ElMessage.warning(`请填写：${missing.join('、')}`)
    return
  }
  // 云端模型会把输入发到第三方，执行前先让人确认数据已脱敏
  if (!(await aiGuard.ensureExternalConfirmed({ onInspect: openMaskPreview }))) {
    return
  }
  running.value = true
  cancelled.value = false
  stopping.value = false
  activeTaskId = null
  const mySeq = ++runSeq
  const controller = new AbortController()
  streamAbort = controller
  output.value = ''
  loadedRecordId.value = null
  excelArtifact.value = null
  finished.value = false
  reasoning.value = ''
  model.value = ''
  latencyMs.value = 0
  refs.value = []
  reviewRequired.value = false
  reviewUnknown.value = false
  adoptedTargets.value = []
  adoptedSummaries.value = []
  maskInfo.value = null
  dedupInfo.value = null
  const startedAt = Date.now()
  try {
    await streamPost(
      `/lab/${capability.value}/stream`,
      {
        variables: buildVariables(),
        // 去重比对域跟着当前项目：不传就只剩功能点，没选功能点时库里一条也比对不上
        projectId: appStore.currentProjectId ?? undefined,
        moduleId: moduleId.value ?? undefined,
        attachmentIds: images.value.map((item) => item.attachmentId),
        templateId: useTemplate.value && templateId.value ? templateId.value : undefined,
      },
      {
        onStart: (frame) => {
          if (mySeq !== runSeq) return
          activeTaskId = frame.taskId == null ? null : Number(frame.taskId)
          egressWarning.value = String(frame.egressWarning ?? '')
          const list = frame.refs
          if (Array.isArray(list)) {
            refs.value = list as KnowledgeRef[]
          }
        },
        onDelta: (content) => {
          if (mySeq !== runSeq) return
          output.value += content
        },
        onReasoning: (content) => {
          if (mySeq !== runSeq) return
          reasoning.value += content
        },
        onUsage: (usage) => {
          if (mySeq !== runSeq) return
          const name = usage.model ?? usage.modelName
          if (typeof name === 'string' && name) {
            model.value = name
          }
        },
        onDegrade,
        onMask: (info) => {
          if (mySeq !== runSeq) return
          maskInfo.value = info
        },
        onDone: (text, frame) => {
          if (mySeq !== runSeq) return
          if (text) {
            output.value = text
          }
          if (frame.mask && typeof frame.mask === 'object') {
            maskInfo.value = frame.mask as MaskInfo
          }
          finished.value = true
          reviewRequired.value = frame.reviewRequired === true
          reviewUnknown.value = frame.reviewUnknown === true
          // done 帧带回落库记录号：采纳走 recordId 幂等键就靠它
          if (frame.recordId != null) {
            loadedRecordId.value = Number(frame.recordId)
          }
          dedupInfo.value = readDedupConclusion(frame.dedup)
          latencyMs.value = Date.now() - startedAt
          // 用例类能力同步生成 Excel 产出，产出面板里直接可下载
          void prepareExcelArtifact()
          // 本次执行已经入库：只刷第 1 页；用户正翻在后面时不拽走列表与正在看的详情
          void loadHistoryQuietly()
        },
        onError: (message) => {
          if (mySeq !== runSeq) return
          // 用户自己点停止时流会以「用户取消」收尾，这是预期结果，不该再弹红色错误
          if (!cancelled.value) {
            ElMessage.error(localizedError(message))
          }
        },
      },
      controller.signal,
    )
  } finally {
    running.value = false
    stopping.value = false
    streamAbort = null
    latencyMs.value = latencyMs.value || Date.now() - startedAt
  }
}

/** 停止执行：先通知后端把任务落成已取消，再断开流，避免模型继续产出。 */
async function stop(): Promise<void> {
  if (!running.value || stopping.value) {
    return
  }
  stopping.value = true
  cancelled.value = true
  const taskId = activeTaskId
  streamAbort?.abort()
  if (taskId) {
    try {
      await labApi.cancelTask(taskId)
    } catch {
      // 流已断开时后端也会把任务判为已取消，这里不再打断用户
    }
  }
  ElMessage.info('已取消本次执行')
}

/**
 * 拼装提交给后端的变量：下拉与多选统一转成可读文本，
 * 多选用「、」连接，避免模型把数组序号当成步骤。
 */
function buildVariables(): Record<string, string> {
  const payload: Record<string, string> = {}
  fields.value.forEach((field) => {
    if (field.type === 'multiselect') {
      const picked = multiValues[field.name] ?? []
      payload[field.name] = picked.map((item) => optionPromptText(field, item)).join('、')
      return
    }
    const raw = values[field.name] ?? ''
    payload[field.name] = field.type === 'select' && raw ? optionPromptText(field, raw) : raw
  })
  return payload
}

function copyOutput(): void {
  if (!output.value) {
    ElMessage.warning('暂无产出')
    return
  }
  void navigator.clipboard.writeText(output.value).then(
    () => ElMessage.success('已复制到剪贴板'),
    () => ElMessage.error('复制失败，请手动选择文本'),
  )
}

function download(): void {
  if (!output.value) {
    ElMessage.warning('暂无产出')
    return
  }
  downloadText(output.value, `${capability.value}-${new Date().toISOString().slice(0, 10)}.md`)
}

function downloadText(text: string, filename: string): void {
  const blob = new Blob([text], { type: 'text/markdown;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  // 文件名兜底：保证下载的文件始终带 .md 扩展名
  link.download = filename || `产出-${new Date().toISOString().slice(0, 10)}.md`
  link.click()
  URL.revokeObjectURL(url)
}

const knowledgeVisible = ref(false)
const savingKnowledge = ref(false)
const knowledgeForm = reactive({ title: '', category: DEFAULT_KNOWLEDGE_CATEGORY, tags: '' })

function saveToKnowledge(): void {
  knowledgeForm.title = `${spec.value?.label ?? capability.value} ${new Date().toLocaleString('zh-CN')}`
  knowledgeForm.category = DEFAULT_KNOWLEDGE_CATEGORY
  knowledgeForm.tags = ''
  knowledgeVisible.value = true
}

async function confirmSaveKnowledge(): Promise<void> {
  if (!knowledgeForm.title.trim()) {
    ElMessage.warning('标题为必填项')
    return
  }
  savingKnowledge.value = true
  try {
    await knowledgeApi.createDraft({
      title: knowledgeForm.title,
      content: output.value,
      summary: output.value.slice(0, 200),
      category: knowledgeForm.category,
      tags: knowledgeForm.tags,
      moduleId: moduleId.value,
      sourceType: 'ai_output',
      producer: capability.value,
    })
    ElMessage.success('已进入待审核池，审核通过后才计入数字资产')
    markAdopted('knowledge', '知识库待审草稿')
    knowledgeVisible.value = false
    // 知识库待审数是实时分区，入池后要重算角标
    await badgeStore.load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    savingKnowledge.value = false
  }
}

/**
 * 标记某类资产已采纳：产出区对应按钮禁用 + 头部摘要文案。
 * 后端 claim_adoption 已按 recordId+target 幂等，这里只做即时的 UI 反馈。
 */
function markAdopted(target: string, summary: string): void {
  if (!adoptedTargets.value.includes(target)) {
    adoptedTargets.value = [...adoptedTargets.value, target]
  }
  if (summary && !adoptedSummaries.value.includes(summary)) {
    adoptedSummaries.value = [...adoptedSummaries.value, summary]
  }
}

function isAdopted(target: string): boolean {
  return adoptedTargets.value.includes(target)
}

/** 中断产出的复制：先确认用户知道内容可能被截断，再落剪贴板。 */
async function copyInterruptedOutput(): Promise<void> {
  try {
    await ElMessageBox.confirm(
      '产出可能被截断，复制内容仅供留档核对，请勿直接采纳。',
      '复制不完整产出',
      { type: 'warning', confirmButtonText: '仍要复制', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await navigator.clipboard.writeText(output.value)
    ElMessage.success('已复制原文')
  } catch {
    ElMessage.error('复制失败，请手动选择文本复制')
  }
}

/** 采纳弹窗里的一行：用例载荷 + 本次判重命中（没命中就没有 dupHit）。 */
interface AdoptRow extends AdoptCaseItem {
  dupHit?: LabDedupHit
}

/** done 帧里的 dedup 是未知类型：不是对象就当作本次没做判定。 */
function readDedupConclusion(raw: unknown): LabDedupConclusion | null {
  if (!raw || typeof raw !== 'object') {
    return null
  }
  return raw as LabDedupConclusion
}

const adoptVisible = ref(false)
const adopting = ref(false)
const adoptRows = ref<AdoptRow[]>([])
/** 当前勾选集：默认不含疑似重复，用户可自行恢复。 */
const adoptSelection = ref<AdoptRow[]>([])
const adoptTable = ref<{
  clearSelection: () => void
  toggleRowSelection: (row: AdoptRow, selected: boolean) => void
} | null>(null)
const requirementOptions = ref<Requirement[]>([])
const adoptModuleOptions = ref<ModuleOption[]>([])
const adoptCaseVersionOptions = ref<Array<{ label: string; value: number }>>([])
const adoptForm = reactive({
  projectId: null as number | null,
  requirementId: null as number | null,
  moduleId: null as number | null,
  versionId: null as number | null,
})

/** 采纳用例弹窗里的需求、功能点、版本都跟随弹窗里选的项目，换项目就重取。 */
async function loadAdoptScope(): Promise<void> {
  const pid = adoptForm.projectId
  adoptForm.requirementId = null
  adoptForm.moduleId = null
  adoptForm.versionId = null
  requirementOptions.value = []
  adoptModuleOptions.value = []
  adoptCaseVersionOptions.value = []
  if (!pid) {
    return
  }
  try {
    const modules = await moduleApi.options(pid, true)
    if (adoptForm.projectId === pid) {
      adoptModuleOptions.value = modules
    }
  } catch {
    adoptModuleOptions.value = []
  }
  try {
    const page = await requirementApi.list({ projectId: pid, pageSize: 100 })
    if (adoptForm.projectId === pid) {
      requirementOptions.value = page.list ?? []
    }
  } catch {
    requirementOptions.value = []
  }
  try {
    const result = await projectVersionApi.list(pid)
    if (adoptForm.projectId === pid) {
      adoptCaseVersionOptions.value = result.list.map((item) => ({
        label: item.versionCode,
        value: item.id as number,
      }))
    }
  } catch {
    adoptCaseVersionOptions.value = []
  }
}

/** 弹窗里换了项目，原来选的需求、功能点、版本都属于上一个项目。 */
function onAdoptProjectChange(): void {
  void loadAdoptScope()
}

/** 把不同能力的 JSON 产出归一成用例草稿结构。 */
function toAdoptItems(raw: unknown): AdoptCaseItem[] {
  if (!Array.isArray(raw)) {
    return []
  }
  const items: AdoptCaseItem[] = []
  for (const entry of raw) {
    if (!entry || typeof entry !== 'object') {
      continue
    }
    const record = entry as Record<string, unknown>
    const title = String(record.title ?? '').trim()
    if (!title) {
      continue
    }
    const rawSteps = record.steps
    const steps = Array.isArray(rawSteps)
      ? rawSteps
          .map((step) => {
            if (typeof step === 'string') {
              return { action: step, expected: '' }
            }
            const item = (step ?? {}) as Record<string, unknown>
            return {
              action: String(item.action ?? item.step ?? ''),
              expected: String(item.expected ?? ''),
            }
          })
          .filter((step) => step.action.trim() || step.expected.trim())
      : []
    items.push({
      title,
      caseType: String(record.caseType ?? 'functional'),
      priority: String(record.priority ?? 'P2'),
      preconditions: String(record.preconditions ?? ''),
      steps,
      expectedResult: String(record.expectedResult ?? record.verifyTarget ?? ''),
      tags: String(record.tags ?? record.module ?? ''),
    })
  }
  return items
}

/**
 * 把本次判重命中贴到采纳行上。
 * 不用 hit.index：它对齐的是收尾后的产出数组，而 toAdoptItems 还会再滤掉没标题的条目，
 * 下标到这里已经二次错位。标题是去重的比对主键，同标题的副本一起标——宁可多标，不漏标。
 */
function withDupMarks(rows: AdoptCaseItem[]): AdoptRow[] {
  // 已被增量模式摘走的命中不在产出里，剩下的才需要让人复核
  const hits = (dedupInfo.value?.items ?? []).filter((hit) => hit.dropped !== true)
  const byTitle = new Map<string, LabDedupHit>()
  for (const hit of hits) {
    const key = String(hit.title ?? '').trim()
    if (key && !byTitle.has(key)) {
      byTitle.set(key, hit)
    }
  }
  return rows.map((row) => {
    const hit = byTitle.get(String(row.title ?? '').trim())
    return hit ? { ...row, dupHit: hit } : { ...row }
  })
}

const adoptSuspectRows = computed(() => adoptRows.value.filter((row) => row.dupHit))

/** 疑似重复是否已全部勾回：决定按钮是「恢复」还是「取消勾选」。 */
const adoptSuspectsRestored = computed(
  () =>
    adoptSuspectRows.value.length > 0 &&
    adoptSuspectRows.value.every((row) => adoptSelection.value.includes(row)),
)

/** 判定口径与比对基数：让用户知道少勾的这几条是按什么判出来的。 */
const adoptDedupText = computed(() => {
  const info = dedupInfo.value
  if (!info || !(Number(info.hitCount ?? 0) || adoptSuspectRows.value.length)) {
    return ''
  }
  const label = String(info.modeLabel || info.mode || '标记')
  const hits = Number(info.hitCount ?? 0)
  const shown = (info.items ?? []).length
  const base =
    `判定口径「${label}」：比对产出 ${Number(info.compared ?? 0)} 条、` +
    `库内基线 ${Number(info.existingTotal ?? 0)} 条，命中 ${hits} 条`
  return hits > shown ? `${base}，另有 ${hits - shown} 条未逐条列出` : base
})

/** 勾选集默认排除疑似重复。 */
function applyAdoptSelection(): void {
  const table = adoptTable.value
  if (!table) {
    return
  }
  table.clearSelection()
  for (const row of adoptRows.value) {
    table.toggleRowSelection(row, !row.dupHit)
  }
}

/** 表格实例要等弹窗渲染完才拿到，重试几次比赌一个 nextTick 稳。 */
async function applyAdoptSelectionWhenMounted(): Promise<void> {
  for (let tick = 0; tick < 3; tick += 1) {
    await nextTick()
    if (adoptTable.value) {
      applyAdoptSelection()
      return
    }
  }
}

function onAdoptSelectionChange(rows: AdoptRow[]): void {
  adoptSelection.value = rows
}

/** 同一个开关负责恢复与反向取消，只动命中行。 */
function toggleAdoptSuspects(): void {
  const table = adoptTable.value
  if (!table) {
    return
  }
  const pick = !adoptSuspectsRestored.value
  for (const row of adoptSuspectRows.value) {
    table.toggleRowSelection(row, pick)
  }
  ElMessage.success(
    pick ? `已恢复勾选 ${adoptSuspectRows.value.length} 条疑似重复` : '已取消勾选疑似重复',
  )
}

/** 命中来源说人话。 */
function dedupSourceText(source?: string): string {
  if (source === 'batch') return '本批次'
  if (source === 'existing') return '库内'
  return source || '-'
}

/** 0–1 的相似度转百分比文案。 */
function similarityPercent(similarity?: number): string {
  return `${Math.round(Number(similarity ?? 0) * 100)}%`
}

/** 命中依据说人话：撞了谁、像到多少、为什么算重复。 */
function dupHitTip(hit: LabDedupHit): string {
  const target = hit.matchedTitle || hit.matchedRef || '未知用例'
  return `${hit.reason || '标题或步骤高度相似'}｜相似度 ${similarityPercent(hit.similarity)}｜撞于${dedupSourceText(hit.source)}「${target}」`
}

async function openAdopt(): Promise<void> {
  // 与后端导出同一口径：裸数组 / {cases|list|data} 包装 / ```json 围栏都认
  const parsed = parseStructured(output.value)
  adoptRows.value = parsed.ok ? withDupMarks(toAdoptItems(unwrapRecords(parsed.value))) : []
  if (!parsed.ok) {
    ElMessage.warning('产出不是合法 JSON，无法自动采纳；请检查原文里的代码块是否完整')
    return
  }
  if (!adoptRows.value.length) {
    // 解析出 0 条时开弹窗只会得到一张空白表：明确告诉用户去原文里定位问题
    ElMessage.warning('产出里没有解析出可采纳的结构化条目；请检查原文 JSON 是否为 {cases:[…]} 包装或条目数组')
    return
  }
  adoptSelection.value = []
  adoptForm.projectId = appStore.currentProjectId
  await loadAdoptScope()
  if (adoptForm.projectId === appStore.currentProjectId) {
    adoptForm.moduleId = moduleId.value
    adoptForm.versionId = versionId.value
  }
  adoptVisible.value = true
  await applyAdoptSelectionWhenMounted()
}

async function confirmAdopt(): Promise<void> {
  if (!adoptForm.projectId) {
    ElMessage.warning('请先选择项目')
    return
  }
  if (!adoptSelection.value.length) {
    ElMessage.warning('请先勾选要采纳的用例')
    return
  }
  adopting.value = true
  try {
    const result = await caseApi.adopt({
      projectId: adoptForm.projectId,
      moduleId: adoptForm.moduleId,
      requirementId: adoptForm.requirementId,
      versionId: adoptForm.versionId,
      cases: adoptSelection.value,
      // recordId + case 是后端幂等键：双击/重试直接回传首次结果
      recordId: loadedRecordId.value ?? undefined,
    })
    ElMessage.success(`已采纳 ${result.count} 条用例`)
    markAdopted('case', `用例 × ${result.count}`)
    adoptVisible.value = false
    await badgeStore.load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '采纳失败')
  } finally {
    adopting.value = false
  }
}

const reportAdoptVisible = ref(false)
const reportAdopting = ref(false)
const reportPeriod = ref<[string, string] | null>(null)
const reportTypeOptions = [
  { label: '测试总结', value: 'summary' },
  { label: '迭代报告', value: 'iteration' },
  { label: '回归报告', value: 'regression' },
  { label: '验收报告', value: 'acceptance' },
]
const reportForm = reactive({
  projectId: null as number | null,
  versionId: null as number | null,
  title: '',
  reportType: 'iteration',
})
const reportVersionOptions = ref<Array<{ label: string; value: number }>>([])

/** 采纳报告弹窗的版本下拉跟随弹窗里选的项目。 */
async function loadReportVersionOptions(): Promise<void> {
  const pid = reportForm.projectId
  reportForm.versionId = null
  reportVersionOptions.value = []
  if (!pid) {
    return
  }
  try {
    const result = await projectVersionApi.list(pid)
    if (reportForm.projectId === pid) {
      reportVersionOptions.value = result.list.map((item) => ({
        label: item.versionCode,
        value: item.id as number,
      }))
    }
  } catch {
    reportVersionOptions.value = []
  }
}

function onReportProjectChange(): void {
  void loadReportVersionOptions()
}

async function openAdoptReport(): Promise<void> {
  reportForm.projectId = appStore.currentProjectId
  await loadReportVersionOptions()
  if (reportVersionOptions.value.some((item) => item.value === versionId.value)) {
    reportForm.versionId = versionId.value
  }
  reportForm.title = `${spec.value?.label ?? '测试报告'} ${new Date().toLocaleDateString('zh-CN')}`
  reportForm.reportType = 'iteration'
  reportPeriod.value = null
  reportAdoptVisible.value = true
}

async function confirmAdoptReport(): Promise<void> {
  if (!reportForm.projectId) {
    ElMessage.warning('请先选择项目')
    return
  }
  if (!reportForm.title.trim()) {
    ElMessage.warning('标题为必填项')
    return
  }
  reportAdopting.value = true
  try {
    const report = await reportApi.adopt({
      projectId: reportForm.projectId,
      versionId: reportForm.versionId,
      title: reportForm.title,
      reportType: reportForm.reportType,
      periodStart: reportPeriod.value?.[0] ?? '',
      periodEnd: reportPeriod.value?.[1] ?? '',
      content: output.value,
    })
    ElMessage.success('已采纳为报告草稿')
    markAdopted('report', '报告草稿')
    reportAdoptVisible.value = false
    await badgeStore.load()
    void router.push(`/reports/${report.id}`)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '采纳失败')
  } finally {
    reportAdopting.value = false
  }
}

/** 脚本产出的入库类别：web / app / api 跟随「目标类型」，性能脚本单独入库。 */
type AutomationCategory = 'web' | 'app' | 'api' | 'performance'

const automationCategory = computed<AutomationCategory>(() => {
  const target = values.targetType ?? 'web'
  if (target === 'app' || target === 'api') {
    return target
  }
  return 'web'
})

const automationScriptButtonLabel = computed(() => {
  const labels: Record<AutomationCategory, string> = {
    web: 'web自动化脚本',
    app: 'app自动化脚本',
    api: '接口自动化脚本',
    performance: '性能测试脚本',
  }
  return labels[automationCategory.value]
})

const importingScript = ref(false)
const importingSqlScript = ref(false)

/** 脚本名：优先用场景首行，其次用项目名，避免生成一串无意义的名字。 */
function scriptNameOf(category: AutomationCategory): string {
  const scenario = (values.scenario ?? '').split('\n')[0].trim()
  const project = (values.projectName ?? '').trim()
  const fallback = category === 'performance' ? '性能脚本' : '自动化脚本'
  return (scenario || project || fallback).slice(0, 60)
}

/**
 * 一键入库：把产出的代码块存成脚本资产，并跳到对应管理页。
 * 后端会按类别从产出里挑代码块（性能取 xml、其余取 python），前端只管传原文。
 * ai=true 时编号走 AI_ 前缀独立序列（AI_AUTO-W / AI_AUTO-A / AI_AUTO-I / AI_PERF），
 * 与人工创建脚本互不干扰。
 */
async function importToAutomation(category: AutomationCategory): Promise<void> {
  if (!output.value.trim()) {
    ElMessage.warning('暂无产出')
    return
  }
  if (!appStore.currentProjectId) {
    ElMessage.warning('请先选择项目，再加入自动化脚本')
    return
  }
  importingScript.value = true
  try {
    const script = await automationApi.createFromOutput({
      output: output.value,
      category,
      name: scriptNameOf(category),
      projectId: appStore.currentProjectId,
      moduleId: moduleId.value ?? undefined,
      description: values.scenario ?? '',
      framework: category === 'performance' ? 'jmeter' : values.framework ?? '',
      language: category === 'performance' ? 'xml' : 'python',
      appPlatforms:
        category === 'app' ? (multiValues.appPlatforms ?? []).join(',') : '',
      targetType: category === 'performance' ? 'performance' : category,
      source: 'ai',
      ai: true,
    })
    ElMessage.success(`已入库：${script.scriptNo}`)
    await badgeStore.load()
    await router.push(`/automation/${category}`)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '入库失败')
  } finally {
    importingScript.value = false
  }
}

/**
 * 一键入库：把 SQL 造数产出存成数据库脚本资产，编号走 AI_SQL-xxx 独立序列。
 */
async function importToSqlScript(): Promise<void> {
  if (!output.value.trim()) {
    ElMessage.warning('暂无产出')
    return
  }
  importingSqlScript.value = true
  try {
    const script = await sqlScriptApi.create({
      name: sqlScriptName(),
      content: output.value,
      projectId: appStore.currentProjectId ?? undefined,
      description: values.intent ?? values.schemaDesc ?? '',
      ai: true,
    })
    ElMessage.success(`已入库：${script.scriptNo}`)
    await badgeStore.load()
    await router.push('/sql-scripts')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '入库失败')
  } finally {
    importingSqlScript.value = false
  }
}

/** SQL 脚本名：优先用意图首行，其次用项目名。 */
function sqlScriptName(): string {
  const intent = (values.intent ?? '').split('\n')[0].trim()
  const project = (values.projectName ?? '').trim()
  return (intent || project || 'SQL 造数脚本').slice(0, 60)
}

const pageActive = ref(true)
let mountedOnce = false

watch(
  () => route.query.text,
  () => {
    // keep-alive 下其他页面的查询变化也会触发，隐藏时不能清掉本页填好的内容
    if (!pageActive.value) {
      return
    }
    if (route.query.text) {
      resetValues()
    }
  },
)

onActivated(() => {
  pageActive.value = true
  const id = Number(route.query.recordId ?? 0)
  if (mountedOnce && id !== (loadedRecordId.value ?? 0)) void loadPipelineRecord()
})

onDeactivated(() => {
  pageActive.value = false
  // 切页不中止旧流会让模型产出继续落到看不见的组件里：离开页面时直接取消
  if (running.value) {
    cancelled.value = true
    streamAbort?.abort()
    if (activeTaskId) {
      void labApi.cancelTask(activeTaskId).catch(() => {})
    }
  }
})
watch(capability, () => {
  // 换能力先断旧流：旧产出的增量帧不允许追加到新能力的产出区
  if (running.value) {
    cancelled.value = true
    streamAbort?.abort()
    if (activeTaskId) {
      void labApi.cancelTask(activeTaskId).catch(() => {})
    }
  }
  running.value = false
  resetValues()
  output.value = ''
  loadedRecordId.value = null
  excelArtifact.value = null
  reasoning.value = ''
  finished.value = false
  cancelled.value = false
  reviewRequired.value = false
  reviewUnknown.value = false
  adoptedTargets.value = []
  adoptedSummaries.value = []
  dedupInfo.value = null
  xmindTree.value = []
  // 换能力就换一套模板：类别不同，已选模板不能再沿用
  useTemplate.value = false
  templateId.value = null
  templateOptions.value = []
  // 换能力就换一批历史：列表、计数、当前查看的记录都要跟着清掉
  outputTab.value = 'current'
  history.value = []
  historyTotal.value = 0
  historyPage.value = 1
  historyDetail.value = null
  void loadHistory(1)
})

async function loadPipelineRecord(): Promise<void> {
  const id = Number(route.query.recordId ?? 0)
  output.value = ''
  model.value = ''
  latencyMs.value = 0
  finished.value = false
  cancelled.value = false
  reviewUnknown.value = false
  adoptedTargets.value = []
  adoptedSummaries.value = []
  loadedRecordId.value = null
  if (!id) return
  try {
    const record = await recordApi.get(id)
    if (record.capability !== capability.value) {
      ElMessage.warning('该执行记录与当前能力不匹配')
      return
    }
    output.value = record.outputText
    model.value = record.model
    latencyMs.value = record.latencyMs ?? 0
    finished.value = Boolean(record.outputText)
    reviewRequired.value = record.reviewRequired
    loadedRecordId.value = record.id
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载流水线产出失败')
  }
}

watch(() => route.query.recordId, () => {
  if (pageActive.value) void loadPipelineRecord()
})

onMounted(async () => {
  // 表单初值只依赖静态配置与路由参数，必须先于任何 await 落定：
  // 放在异步加载之后会在慢后端下晚到，把用户已切换的数据模式/已填内容重置掉
  resetValues()
  await labStore.loadAllCapabilities()
  if (!spec.value) {
    // 能力已下线的旧书签：留在只有裸编码的空壳页没有意义，退回能力总览
    ElMessage.warning('该能力已下线，已返回能力总览')
    void router.replace('/lab')
    return
  }
  await labStore.loadModuleOptions(appStore.currentProjectId ?? undefined)
  syncModulePath()
  await loadVersionOptions()
  if (route.query.recordId) {
    await loadPipelineRecord()
  }
  void loadHistory(1)
  void categoryStore.load()
  window.addEventListener('paste', onPaste)
  mountedOnce = true
})

onUnmounted(() => {
  window.removeEventListener('paste', onPaste)
  // 页面销毁后附件不再可用，顺手清掉，避免 data/attachments 残留
  const ids = [
    ...documents.value.map((item) => item.attachmentId),
    ...images.value.map((item) => item.attachmentId),
  ]
  void Promise.allSettled(ids.map((id) => labApi.deleteAttachment(id)))
})

async function loadVersionOptions(): Promise<void> {
  const projectId = appStore.currentProjectId
  if (!projectId) {
    versionOptions.value = []
    return
  }
  try {
    const result = await projectVersionApi.list(projectId)
    versionOptions.value = result.list.map((item) => ({
      label: item.versionCode,
      value: item.id as number,
    }))
  } catch {
    versionOptions.value = []
  }
}

watch(
  () => appStore.currentProjectId,
  (projectId) => {
    /** 换项目后原来的功能点、版本都属于上一个项目，留着会把资产挂错地方。 */
    moduleId.value = null
    versionId.value = null
    void labStore.loadModuleOptions(projectId ?? undefined)
    void loadVersionOptions()
  },
)

watch(moduleId, () => {
  syncModulePath()
})

// 目标类型变化时，框架候选项随之变化，已选框架不再适用就自动切换
watch(
  () => values.targetType,
  () => {
    syncFrameworkOptions()
  },
)

// 鸿蒙只能上 Hypium、iOS / Android 上 Appium，平台一改框架候选项就要重算
watch(
  () => (multiValues.appPlatforms ?? []).join(','),
  () => {
    syncFrameworkOptions()
  },
)
</script>

<style scoped>
.cap-tag {
  margin-left: 8px;
  vertical-align: middle;
}

/* 标题下方的提示词来源与说明 */
.cap-sub {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: -4px 0 12px;
  font-size: 13px;
  color: var(--aitp-text-weak);
}

.cap-sub__prompt {
  font-family: 'Cascadia Mono', Consolas, monospace;
  padding: 1px 6px;
  border: 1px solid var(--aitp-border);
  border-radius: 4px;
  background: var(--aitp-subtle);
}

/* 两条生成路径的切换：SQL 走模型，文件走本机 */
.cap-mode {
  margin: 0 0 12px;
}

.cap-field-label {
  /* 标签列窄，"选填"标记放不下时整体换到下一行，别把标签文字拆散 */
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: 2px 6px;
  width: 100%;
}

.cap-field-label__text {
  white-space: nowrap;
}

.cap-field-optional {
  font-size: 11px;
  height: 18px;
  padding: 0 4px;
}

.cap-field-select {
  width: 100%;
}

/* 产出物模板：开关 + 同类模板下拉 */
.cap-template {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  width: 100%;
}

.cap-template__select {
  width: 240px;
}

.cap-template__kind {
  margin-left: 8px;
  font-size: 12px;
  color: var(--aitp-text-weak);
}

.cap-template__hint {
  font-size: 12px;
  color: var(--aitp-text-weak);
}

/* 附件区：文档导入 + 图片贴入 */
.cap-attachments {
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: 100%;
}

.cap-attachments__actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.cap-attachments__hint {
  font-size: 12px;
  color: var(--aitp-text-weak);
}

.cap-attachments__docs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.cap-attachments__list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.cap-attachment {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 6px;
  border: 1px solid var(--aitp-border);
  border-radius: 6px;
}

.cap-attachment__thumb {
  width: 56px;
  height: 40px;
  object-fit: cover;
  border-radius: 4px;
  background: var(--aitp-bg);
}

.cap-attachment__meta {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 3px;
  flex: 1;
  min-width: 0;
}

.cap-attachment__name {
  font-size: 12px;
  color: var(--aitp-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 100%;
}

.cap-layout {
  display: grid;
  grid-template-columns: minmax(340px, 460px) 1fr;
  gap: 12px;
  align-items: start;
}

.cap-input {
  max-height: calc(100vh - 150px);
  overflow-y: auto;
}

.cap-output {
  min-height: 420px;
}

.cap-output__head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  margin-bottom: 10px;
}

.cap-output__loading {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--aitp-text-weak);
  margin-bottom: 10px;
}

/* 本次执行生成的 Excel 产出：一条常驻的下载条 */
.cap-artifact {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 12px;
  margin-bottom: 10px;
  border: 1px solid var(--el-color-success-light-5, #b3e19d);
  border-radius: 6px;
  background: var(--aitp-subtle);
}

.cap-artifact__body {
  display: flex;
  flex-direction: column;
  gap: 2px;
  flex: 1;
  min-width: 0;
}

.cap-artifact__title {
  font-size: 13px;
  font-weight: 600;
}

.cap-artifact__meta {
  font-size: 12px;
  color: var(--aitp-text-weak);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* ---- 历史产出：左列表 + 右原文 ---- */
.cap-history {
  display: grid;
  grid-template-columns: minmax(200px, 240px) 1fr;
  gap: 12px;
  align-items: start;
}

.cap-history__side {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
  padding-right: 12px;
  border-right: 1px solid var(--aitp-border);
}

.cap-history__list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: calc(100vh - 340px);
  min-height: 280px;
  overflow-y: auto;
}

.cap-history__item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  width: 100%;
  padding: 8px 10px;
  text-align: left;
  font: inherit;
  color: var(--aitp-text);
  background: var(--aitp-panel);
  border: 1px solid var(--aitp-border);
  border-radius: 6px;
  cursor: pointer;
  transition: all 0.15s;
}

.cap-history__item:hover {
  border-color: var(--el-color-primary);
  background: var(--aitp-hover);
}

.cap-history__item.is-active {
  border-color: var(--el-color-primary);
  background: var(--aitp-primary-soft);
}

.cap-history__item-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.cap-history__time {
  font-size: 12px;
  color: var(--aitp-text-weak);
  white-space: nowrap;
}

.cap-history__summary {
  font-size: 13px;
  line-height: 1.5;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  word-break: break-word;
}

.cap-history__meta {
  display: flex;
  gap: 10px;
  font-size: 12px;
  color: var(--aitp-text-weak);
}

.cap-history__pager {
  justify-content: center;
}

.cap-history__view {
  min-width: 0;
  max-height: calc(100vh - 340px);
  overflow-y: auto;
}

.cap-history__view-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 6px 12px;
  padding-bottom: 8px;
  margin-bottom: 8px;
  border-bottom: 1px solid var(--aitp-border);
}

.cap-history__view-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 10px;
  min-width: 0;
}

.cap-history__view-actions {
  display: flex;
  align-items: center;
  flex-shrink: 0;
}

.cap-history__view-actions :deep(.el-button + .el-button) {
  margin-left: 8px;
}

.cap-output__json {
  background: var(--aitp-subtle);
  border: 1px solid var(--aitp-border);
  border-radius: 6px;
  padding: 12px;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: 'Cascadia Mono', Consolas, monospace;
  font-size: 12px;
  margin: 0;
}

.cap-refs {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px solid var(--aitp-border);
}

.cap-refs__title {
  font-size: 13px;
  color: var(--aitp-text-weak);
}

.cap-refs__item {
  cursor: pointer;
}

.egress-alert {
  margin-top: 4px;
}

/*
 * 操作按钮会换行（面板窄的时候），用 gap 统一控制横竖间距。
 * Element Plus 默认给相邻按钮加 margin-left:12px，换行后第一颗按钮会多出一个左边距、
 * 两行之间也会顶在一起，这里把它清掉改由 gap 负责。
 */
.cap-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px 12px;
  width: 100%;
}

.cap-actions :deep(.el-button + .el-button) {
  margin-left: 0;
}

.cap-actions__hint {
  font-size: 12px;
  line-height: 1.5;
  color: var(--aitp-text-weak);
}

/* 产出物操作条：复制 / 下载 / 导出 / 采纳 / 入库都挂在产出区 */
.cap-output__actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
}

.cap-output__actions :deep(.el-button + .el-button) {
  margin-left: 0;
}

.adopt-alert {
  margin-top: 12px;
}

/* GAP-29：去重结论贴着采纳表，勾没勾上少的条数要当场看得见 */
.adopt-dedup {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 8px;
  padding: 9px 12px;
  border: 1px solid color-mix(in srgb, var(--aitp-note-warning) 16%, transparent);
  border-left: 3px solid var(--aitp-note-warning);
  border-radius: 10px;
  background: color-mix(in srgb, var(--aitp-note-warning) 5%, var(--aitp-panel));
}

.adopt-dedup__text {
  flex: 1;
  font-size: 12px;
  line-height: 1.6;
}

.adopt-dup-title {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

/* 生成去重结论块：需求导入/测试点等非采纳弹窗路径也能看到判重过程 */
.cap-dedup {
  margin-top: 12px;
  padding: 10px 12px;
  border: 1px solid var(--aitp-border);
  border-left: 3px solid var(--el-color-info);
  border-radius: 10px;
  background: var(--aitp-panel);
}

.cap-dedup__head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}

.cap-dedup__title {
  font-weight: 600;
  font-size: 13px;
}

.cap-dedup__hint {
  font-size: 12px;
}

.cap-dedup__alert {
  margin-bottom: 8px;
}

.cap-dedup__metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  font-size: 12px;
  margin-bottom: 6px;
}

.cap-dedup__metrics strong {
  font-size: 14px;
}

.cap-dedup__notes {
  margin: 0 0 8px;
  padding-left: 18px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--el-color-warning);
}

.mask-preview {
  margin-top: 12px;
  border: 1px solid var(--aitp-border);
  border-radius: 6px;
  overflow: hidden;
}

.mask-preview__row {
  display: flex;
  justify-content: space-between;
  padding: 8px 12px;
  font-size: 13px;
}

.mask-preview__row + .mask-preview__row {
  border-top: 1px solid var(--aitp-border);
}

.mask-preview__note {
  margin: 12px 0 0;
  font-size: 12px;
  line-height: 1.6;
}
</style>
