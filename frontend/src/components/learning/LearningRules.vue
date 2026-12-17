<script setup lang="ts">
/**
 * F05 指标计算规则说明（固定首版口径，与后端 learning_stats_service.py、任务书 §3 一致）。
 */
const rules: { term: string; definition: string }[] = [
  {
    term: '记录使用时长',
    definition:
      '仅统计「已完成」且可确认主动签退（auto_completed=false）、签到签退时间齐全且签退晚于签到的记录；逐单取真实差值，按秒汇总后换算为小时/分钟，正值不足 1 分钟显示“<1 分钟”。不补齐计划时段，不纳入自动结束。仅统计签到至主动签退的记录，不能证明全程在座。',
  },
  {
    term: '学习天数',
    definition:
      '已完成、有有效签到且结束时间晚于签到的记录按预约使用日期去重，含带签到依据的自动结束；同日多次记 1 天。按有签到记录的完成日统计，含自动结束。',
  },
  {
    term: '完成次数',
    definition:
      '已完成预约单按 ID 去重，包含自动结束及时间字段不完整的已完成单；下方注明“其中自动结束 N 次”，异常记录不补造时长。',
  },
  {
    term: '履约率',
    definition:
      '已完成数 ÷（已完成数 + 已违约数），显示 1 位小数并附分子分母；分母为 0 显示“暂无数据”（只有违约时显示 0.0%）。仅按预约最终状态计数，不使用累计违约次数或违约明细行数。',
  },
  {
    term: '常用自习室',
    definition:
      '按本人已完成单、以房间 ID 分组聚合，次数降序、同次数按房间 ID 升序取前 3；展示房间名、完成次数和占全部完成单的比例。关联缺失时显示“历史自习室”，不合并不同 ID 的同名房间。',
  },
  {
    term: '统计范围与数据来源',
    definition:
      '所有指标按预约使用日期（reserve_date）归组，区间两端自然日均含：近 7 天 = 今天及前 6 天，近 30 天 = 今天及前 29 天，按月截至今天、不能选未来月。待使用、使用中、已取消及未来新增的待确认状态不计入；已违约仅参与履约率与违约次数；统计不改变任何预约状态；缺少记录不代表学习了 0 分钟。数据仅来自当前登录学生本人的预约、座位、自习室记录（只读），不展示他人信息。',
  },
]
</script>

<template>
  <header class="ssr-card__head">
    <h3>指标计算规则说明</h3>
    <span class="ssr-text-muted">首版固定口径 · 按预约使用日期归组</span>
  </header>

  <dl class="rules">
    <div v-for="rule in rules" :key="rule.term" class="rules__item">
      <dt>{{ rule.term }}</dt>
      <dd>{{ rule.definition }}</dd>
    </div>
  </dl>
</template>

<style scoped>
.rules {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin: 0;
}

.rules__item {
  display: flex;
  gap: 12px;
  align-items: flex-start;
}

.rules__item dt {
  flex: 0 0 112px;
  color: var(--ssr-ink);
  font-size: var(--ssr-font-note);
  font-weight: 600;
  line-height: 1.7;
}

.rules__item dd {
  flex: 1 1 auto;
  min-width: 0;
  margin: 0;
  color: var(--ssr-muted-ink);
  font-size: var(--ssr-font-note);
  line-height: 1.7;
}

@media (max-width: 720px) {
  .rules__item {
    flex-direction: column;
    gap: 2px;
  }

  .rules__item dt {
    flex: none;
  }
}
</style>
