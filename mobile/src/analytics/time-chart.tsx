import { useState } from 'react';
import { Pressable, StyleSheet, useWindowDimensions, View, type LayoutChangeEvent } from 'react-native';
import Svg, { Circle, Line, Path, Text as SvgText } from 'react-native-svg';

import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { useAppTheme } from '@/hooks/use-app-theme';
import type { ColorName } from '@/theme/tokens';
import { dayNumber, niceTicks, shortDate, type ChartPoint } from '@/analytics/analytics-api';

const HEIGHT = 180;
// Room for the axis labels at the default font size; it grows with the labels
const AXIS_LEFT = 44;
const AXIS_BOTTOM = 22;
const LABEL_SIZE = 11;
/** Axis labels follow the system font size up to this factor, so the plot keeps most of its height */
const MAX_LABEL_SCALE = 1.6;
const TOP = 8;
const RIGHT = 8;
// dataviz mark specs
const MAX_BAR = 24;
const BAR_RADIUS = 4;
const MARKER_RADIUS = 4;
const RING = 2;
/** Above this many points the line shows only its last marker */
const MAX_MARKERS = 31;

type TimeChartProps = {
  /** Read by screen readers before the values, for example "Weight" */
  title: string;
  points: ChartPoint[];
  kind: 'line' | 'bar';
  color: ColorName;
  /** First and last day of the period */
  from: string;
  to: string;
  /** Days one bar stands for: 1 per day, 7 per week (keeps bars inside the plot) */
  stepDays?: number;
  /** The value axis reaches at least this, for example 100 for a percentage */
  axisMax?: number;
  format: (value: number) => string;
};

/** A point with a value; a null one (a compliance week without a plan) is a gap */
type Valued = { date: string; value: number };

/** Path of a bar with 4 px rounded corners at its data end and a square baseline */
function barPath(x: number, y: number, width: number, height: number): string {
  const r = Math.min(BAR_RADIUS, width / 2, height);
  return [
    `M${x},${y + height}`,
    `V${y + r}`,
    `Q${x},${y} ${x + r},${y}`,
    `H${x + width - r}`,
    `Q${x + width},${y} ${x + width},${y + r}`,
    `V${y + height}`,
    'Z',
  ].join(' ');
}

/** One series over time; tap it to read a value, or open the table (dataviz: single series, no legend) */
export function TimeChart({ title, points, kind, color, from, to, stepDays = 1, axisMax, format }: TimeChartProps) {
  const { colors, spacing } = useAppTheme();
  const { fontScale } = useWindowDimensions();
  const labelScale = Math.min(Math.max(fontScale, 1), MAX_LABEL_SCALE);
  const labelSize = LABEL_SIZE * labelScale;
  const axisLeft = Math.round(AXIS_LEFT * labelScale);
  const axisBottom = Math.round(AXIS_BOTTOM * labelScale);
  const [width, setWidth] = useState(0);
  const [selected, setSelected] = useState<number | null>(null);
  const [table, setTable] = useState(false);

  const sorted = [...points].sort((a, b) => dayNumber(a.date) - dayNumber(b.date));
  const valued = sorted.filter((p): p is Valued => p.value !== null);
  const values = valued.map((p) => p.value);
  const low = Math.min(...values);
  const high = Math.max(...values);
  const show = (value: number | null) => (value === null ? 'no data' : format(value));
  // Bars grow from zero; a weight line is read for its change, so its axis fits the values
  const ticks = kind === 'bar' ? niceTicks(0, Math.max(high, axisMax ?? 1)) : niceTicks(low, high);
  const yMin = ticks[0];
  const yMax = ticks[ticks.length - 1];

  const half = kind === 'bar' ? stepDays / 2 : 0;
  const start = Math.min(dayNumber(from), ...sorted.map((p) => dayNumber(p.date))) - half;
  const end = Math.max(dayNumber(to), ...sorted.map((p) => dayNumber(p.date))) + half;
  const plotWidth = Math.max(width - axisLeft - RIGHT, 1);
  const plotHeight = HEIGHT - TOP - axisBottom;
  const x = (iso: string) => axisLeft + ((dayNumber(iso) - start) / Math.max(end - start, 1)) * plotWidth;
  const y = (value: number) => TOP + (1 - (value - yMin) / Math.max(yMax - yMin, 1e-9)) * plotHeight;

  const xs = sorted.map((p) => x(p.date));
  const gaps = xs.slice(1).map((value, i) => value - xs[i]);
  const slot = Math.min(plotWidth / Math.max(sorted.length, 1), ...gaps);
  const barWidth = Math.max(3, Math.min(MAX_BAR, slot - 2));

  const pick = (locationX: number) => {
    let best = 0;
    xs.forEach((value, i) => {
      if (Math.abs(value - locationX) < Math.abs(xs[best] - locationX)) best = i;
    });
    setSelected(best === selected ? null : best);
  };

  const point = selected !== null ? sorted[selected] : null;
  const last = valued[valued.length - 1];
  const summary =
    `${title}: ${valued.length} ${valued.length === 1 ? 'value' : 'values'} from ${shortDate(valued[0].date)} ` +
    `to ${shortDate(last.date)}. Lowest ${format(low)}, highest ${format(high)}, last ${format(last.value)}.`;
  // A line breaks at a null point instead of joining across the gap
  const linePath = sorted
    .map((p, i) =>
      p.value === null ? '' : `${i === 0 || sorted[i - 1].value === null ? 'M' : 'L'}${xs[i]},${y(p.value)}`,
    )
    .join(' ');

  return (
    <View style={{ gap: spacing.sm }}>
      <AppText variant="caption" color="textMuted" accessibilityLiveRegion="polite">
        {point
          ? `${shortDate(point.date)}: ${show(point.value)}`
          : `Last: ${format(last.value)} on ${shortDate(last.date)}`}
      </AppText>
      <Pressable
        onLayout={(event: LayoutChangeEvent) => setWidth(event.nativeEvent.layout.width)}
        onPress={(event) => pick(event.nativeEvent.locationX)}
        accessibilityRole="image"
        accessibilityLabel={summary}
        accessibilityHint="Tap the chart to read a value. The table lists all values."
        style={styles.plot}>
        {width > 0 ? (
          <Svg width={width} height={HEIGHT}>
            {ticks.map((tick) => (
              <Line
                key={`grid-${tick}`}
                x1={axisLeft}
                x2={width - RIGHT}
                y1={y(tick)}
                y2={y(tick)}
                stroke={colors.border}
                strokeWidth={1}
              />
            ))}
            {ticks.map((tick) => (
              <SvgText
                key={`tick-${tick}`}
                x={axisLeft - 6}
                y={y(tick) + labelSize * 0.35}
                fontSize={labelSize}
                fill={colors.textMuted}
                textAnchor="end">
                {Math.abs(tick) >= 10000 ? `${tick / 1000}K` : tick.toLocaleString('en-US')}
              </SvgText>
            ))}
            <SvgText x={axisLeft} y={HEIGHT - 6} fontSize={labelSize} fill={colors.textMuted} textAnchor="start">
              {shortDate(from)}
            </SvgText>
            <SvgText x={width - RIGHT} y={HEIGHT - 6} fontSize={labelSize} fill={colors.textMuted} textAnchor="end">
              {shortDate(to)}
            </SvgText>

            {point ? (
              <Line
                x1={xs[selected!]}
                x2={xs[selected!]}
                y1={TOP}
                y2={TOP + plotHeight}
                stroke={colors.textMuted}
                strokeWidth={1}
              />
            ) : null}

            {kind === 'bar'
              ? sorted.map((p, i) => {
                  if (p.value === null) return null;
                  const top = y(Math.max(p.value, 0));
                  const height = Math.max(y(0) - top, p.value > 0 ? 1 : 0);
                  return height > 0 ? (
                    <Path
                      key={p.date}
                      d={barPath(xs[i] - barWidth / 2, top, barWidth, height)}
                      fill={colors[color]}
                      opacity={selected === null || selected === i ? 1 : 0.45}
                    />
                  ) : null;
                })
              : null}

            {kind === 'line' ? (
              <>
                <Path
                  d={linePath}
                  stroke={colors[color]}
                  strokeWidth={2}
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  fill="none"
                />
                {sorted.map((p, i) =>
                  p.value !== null && (sorted.length <= MAX_MARKERS || i === sorted.length - 1 || i === selected) ? (
                    <Circle
                      key={p.date}
                      cx={xs[i]}
                      cy={y(p.value)}
                      r={i === selected ? MARKER_RADIUS + 1 : MARKER_RADIUS}
                      fill={colors[color]}
                      stroke={colors.surface}
                      strokeWidth={RING}
                    />
                  ) : null,
                )}
              </>
            ) : null}
          </Svg>
        ) : null}
      </Pressable>

      <Button
        title={table ? 'Hide table' : 'Show as table'}
        variant="ghost"
        onPress={() => setTable((open) => !open)}
      />
      {table ? (
        <View accessibilityLabel={`${title} values`}>
          {sorted.map((p) => (
            <View key={p.date} style={[styles.row, { borderColor: colors.border, paddingVertical: spacing.xs }]}>
              <AppText style={styles.fill}>{shortDate(p.date)}</AppText>
              <AppText>{show(p.value)}</AppText>
            </View>
          ))}
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  plot: { height: HEIGHT, width: '100%' },
  row: { flexDirection: 'row', borderBottomWidth: StyleSheet.hairlineWidth },
  fill: { flex: 1 },
});
