import { describe, expect, it } from 'vitest'

import type { MatrixCell, MatrixGroup } from '@/components/booking/types'
import type { Area, Seat } from '@/types'
import { buildSeatMapLayout } from '@/utils/seatMapLayout'
import type { SeatMapLayout } from '@/utils/seatMapLayout'

function makeSeat(id: number, overrides: Partial<Seat> = {}): Seat {
  return {
    id,
    room_id: 1,
    area_id: 1,
    seat_no: `A-${String(id).padStart(2, '0')}`,
    seat_type: '标准座位',
    has_power: false,
    near_window: false,
    status: '可用',
    pos_x: null,
    pos_y: null,
    layout_x: null,
    layout_y: null,
    ...overrides,
  }
}

function makeCell(seat: Seat, matched = true): MatrixCell {
  return { seat, state: 'free', occupancy: '', matched }
}

function makeGroup(
  key: string,
  title: string,
  seats: Seat[],
  matched: boolean[] = [],
): MatrixGroup {
  return {
    key,
    title,
    note: '',
    cells: seats.map((seat, index) => makeCell(seat, matched[index] ?? true)),
  }
}

/** 只比较几何信息：chairs 里的 cell 带有 matched 标记，比较整个对象会掩盖布局差异。 */
function geometry(layout: SeatMapLayout) {
  return {
    width: layout.width,
    height: layout.height,
    zones: layout.zones,
    tables: layout.tables,
    chairs: layout.chairs.map(({ key, tableId, x, y, w, h, orientation }) => ({
      key,
      tableId,
      x,
      y,
      w,
      h,
      orientation,
    })),
    hasWindow: layout.hasWindow,
  }
}

function seatsIn(count: number, startId = 1, overrides: Partial<Seat> = {}): Seat[] {
  return Array.from({ length: count }, (_, index) => makeSeat(startId + index, overrides))
}

describe('buildSeatMapLayout 基础行为', () => {
  it('没有可用座位时返回空布局与默认画布尺寸', () => {
    expect(buildSeatMapLayout([])).toEqual({
      width: 760,
      height: 580,
      zones: [],
      tables: [],
      chairs: [],
      hasWindow: false,
    })
    expect(buildSeatMapLayout([makeGroup('1', 'A 区', [])]).chairs).toEqual([])
  })

  it('每个座位恰好生成一把椅子，桌子 id 唯一', () => {
    const seats = seatsIn(7)
    const layout = buildSeatMapLayout([makeGroup('1', '中央开放区', seats)])

    const chairSeatIds = layout.chairs.map((chair) => chair.cell.seat.id).sort((a, b) => a - b)
    expect(chairSeatIds).toEqual(seats.map((seat) => seat.id))
    expect(chairSeatIds).toHaveLength(new Set(chairSeatIds).size)

    const tableIds = layout.tables.map((table) => table.id)
    expect(tableIds).toHaveLength(new Set(tableIds).size)
  })

  it('相同输入重复构建结果完全一致（布局可复现）', () => {
    const groups = [makeGroup('1', '窗边静区', seatsIn(6, 1, { near_window: true }))]
    expect(buildSeatMapLayout(groups)).toEqual(buildSeatMapLayout(groups))
  })

  it('筛选标记不参与布局：命中与否不改变分区、桌子与椅子位置', () => {
    const seats = seatsIn(6)
    const allMatched = buildSeatMapLayout([makeGroup('1', '中央开放区', seats)])
    const partlyMatched = buildSeatMapLayout([
      makeGroup('1', '中央开放区', seats, [true, false, true, false, true, false]),
    ])

    expect(geometry(partlyMatched)).toEqual(geometry(allMatched))
  })

  it('中央开放区按 2 人一桌拆分，5 个座位得到 3 张桌', () => {
    const layout = buildSeatMapLayout([makeGroup('1', '中央开放区', seatsIn(5))])

    expect(layout.zones[0].kind).toBe('central')
    expect(layout.tables).toHaveLength(3)
    for (const table of layout.tables) {
      const chairs = layout.chairs.filter((chair) => chair.tableId === table.id)
      expect(chairs.length).toBeLessThanOrEqual(2)
    }
  })

  it('桌子编号取座位号前缀（B-01 → B1）', () => {
    const layout = buildSeatMapLayout([
      makeGroup('1', '中央开放区', [
        makeSeat(1, { seat_no: 'B-01' }),
        makeSeat(2, { seat_no: 'B-02' }),
      ]),
    ])

    expect(layout.tables.map((table) => table.label)).toEqual(['B1'])
  })
})

describe('buildSeatMapLayout 分区推断', () => {
  it('按分区名称识别窗边/电源区，并补充对应标签', () => {
    const areas: Area[] = [
      { id: 1, room_id: 1, name: '窗边静区' },
      { id: 2, room_id: 1, name: '电源长桌' },
    ]
    const layout = buildSeatMapLayout(
      [
        makeGroup('1', '窗边静区', seatsIn(4, 1, { area_id: 1, near_window: true })),
        makeGroup('2', '电源长桌', seatsIn(4, 21, { area_id: 2, has_power: true })),
      ],
      areas,
    )

    expect(layout.zones.map((zone) => zone.kind)).toEqual(['window', 'power'])
    expect(layout.hasWindow).toBe(true)
    expect(
      layout.tables
        .filter((table) => table.zoneId === '1')
        .every((table) => table.tags.includes('窗')),
    ).toBe(true)
    expect(
      layout.tables
        .filter((table) => table.zoneId === '2')
        .every((table) => table.tags.includes('电')),
    ).toBe(true)
  })

  it('名称无线索时按座位属性推断；任一靠窗座位即标记 hasWindow', () => {
    const seats = [makeSeat(1), makeSeat(2), makeSeat(3, { near_window: true })]
    const layout = buildSeatMapLayout([makeGroup('1', 'A 区', seats)])

    expect(layout.zones[0].kind).toBe('central')
    expect(layout.hasWindow).toBe(true)
  })

  it('窗边区按 4 人一桌拆分', () => {
    const layout = buildSeatMapLayout([
      makeGroup('1', '窗边静区', seatsIn(6, 1, { near_window: true })),
    ])

    expect(layout.tables).toHaveLength(2)
    expect(layout.chairs).toHaveLength(6)
  })
})

describe('buildSeatMapLayout 几何边界', () => {
  it('常规分区布局中桌椅都落在各自分区内', () => {
    const areas: Area[] = [
      { id: 1, room_id: 1, name: '窗边静区' },
      { id: 2, room_id: 1, name: '电源长桌' },
      { id: 3, room_id: 1, name: '静音角' },
      { id: 4, room_id: 1, name: '中央开放区' },
    ]
    const layout = buildSeatMapLayout(
      [
        makeGroup('1', '窗边静区', seatsIn(8, 1, { area_id: 1, near_window: true })),
        makeGroup('2', '电源长桌', seatsIn(4, 21, { area_id: 2, has_power: true })),
        makeGroup('3', '静音角', seatsIn(5, 41, { area_id: 3 })),
        makeGroup('4', '中央开放区', seatsIn(7, 61, { area_id: 4 })),
      ],
      areas,
    )

    const zoneByTable = new Map(
      layout.tables.map((table) => [
        table.id,
        layout.zones.find((zone) => zone.id === table.zoneId),
      ]),
    )

    for (const table of layout.tables) {
      const zone = zoneByTable.get(table.id)
      expect(zone).toBeDefined()
      expect(table.x).toBeGreaterThanOrEqual(zone!.x - 0.001)
      expect(table.y).toBeGreaterThanOrEqual(zone!.y - 0.001)
      expect(table.x + table.w).toBeLessThanOrEqual(zone!.x + zone!.w + 0.001)
      expect(table.y + table.h).toBeLessThanOrEqual(zone!.y + zone!.h + 0.001)
    }

    for (const chair of layout.chairs) {
      const zone = zoneByTable.get(chair.tableId)
      expect(zone).toBeDefined()
      expect(chair.x).toBeGreaterThanOrEqual(zone!.x - 0.001)
      expect(chair.y).toBeGreaterThanOrEqual(zone!.y - 0.001)
      expect(chair.x + chair.w).toBeLessThanOrEqual(zone!.x + zone!.w + 0.001)
      expect(chair.y + chair.h).toBeLessThanOrEqual(zone!.y + zone!.h + 0.001)
    }
  })

  it('带自由布局坐标的座位按归一化中心坐标覆盖自动排布位置', () => {
    const auto = buildSeatMapLayout([makeGroup('1', '中央开放区', [makeSeat(1)])])
    const moved = buildSeatMapLayout([
      makeGroup('1', '中央开放区', [makeSeat(1, { layout_x: 0.3, layout_y: 0.2 })]),
    ])
    const chair = moved.chairs[0]
    expect(chair).toBeDefined()
    expect(chair.x + chair.w / 2).toBeCloseTo(moved.width * 0.3, 0)
    expect(chair.y + chair.h / 2).toBeCloseTo(moved.height * 0.2, 0)
    expect(chair.x).not.toBe(auto.chairs[0].x)
    expect(chair.y).not.toBe(auto.chairs[0].y)
  })

  it('自由布局坐标被限制在地图边界内', () => {
    const layout = buildSeatMapLayout([
      makeGroup('1', '中央开放区', [makeSeat(1, { layout_x: 0, layout_y: 1 })]),
    ])
    const chair = layout.chairs[0]
    expect(chair.x).toBeGreaterThanOrEqual(22)
    expect(chair.y + chair.h).toBeLessThanOrEqual(layout.height - 21)
  })
})
