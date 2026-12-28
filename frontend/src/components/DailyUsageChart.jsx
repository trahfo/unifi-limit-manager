import React, { useEffect, useMemo, useState } from 'react';
import { DEVICE_COLORS, fmtLongDay, fmtMB, fmtShortDay } from '../utils/format.js';

const RANGE_OPTIONS = [7, 14, 30];

/**
 * Stacked daily bandwidth bar chart with 7/14/30-day range switching and per-device breakdown.
 */
export default function DailyUsageChart({ rule }) {
  const [range, setRange] = useState(7);
  const stats = rule.daily_stats;
  const fullSeries = useMemo(() => (stats?.series ? stats.series : []), [stats]);
  const visibleSeries = useMemo(
    () => fullSeries.slice(-range),
    [fullSeries, range]
  );
  const devices = useMemo(() => (stats?.devices ? stats.devices : []), [stats]);
  const todayDate = (rule.last_reset_boundary || '').slice(0, 10);

  const [selectedDate, setSelectedDate] = useState(todayDate);

  useEffect(() => {
    if (!visibleSeries.some((d) => d.date === selectedDate)) {
      const last = visibleSeries[visibleSeries.length - 1];
      setSelectedDate(last ? last.date : todayDate);
    }
  }, [visibleSeries, selectedDate, todayDate]);

  if (!stats || visibleSeries.length === 0) return null;

  const isDense = range === 30;
  const limitMb = Number(rule.daily_limit_mb || stats.daily_limit_mb || 0);
  const maxDayMb = Math.max(
    ...visibleSeries.map((d) => Number(d.total_mb || 0)),
    0
  );
  const chartMax = Math.max(maxDayMb, limitMb > 0 ? limitMb * 1.1 : 0, 10);
  const limitBottomPct = limitMb > 0 ? Math.min(96, (limitMb / chartMax) * 100) : null;

  const activeDay =
    visibleSeries.find((d) => d.date === selectedDate) ||
    visibleSeries[visibleSeries.length - 1];

  return (
    <div className="stats-box">
      <div className="stats-box-header">
        <span className="devices-header" style={{ marginBottom: 0 }}>
          Verbrauch pro Tag
        </span>
        <div className="range-toggle" role="group" aria-label="Zeitraum">
          {RANGE_OPTIONS.map((d) => (
            <button
              key={d}
              type="button"
              className={`range-btn ${range === d ? 'active' : ''}`}
              onClick={() => setRange(d)}
            >
              {d} Tage
            </button>
          ))}
        </div>
      </div>

      <div className="chart-shell">
        <div className="chart-area">
          {limitBottomPct !== null && (
            <div
              className="chart-limit-line"
              style={{ bottom: `${limitBottomPct}%` }}
              title={`Tageslimit: ${fmtMB(limitMb)}`}
            >
              <span className="chart-limit-label">Limit {fmtMB(limitMb)}</span>
            </div>
          )}

          <div
            className={`chart-bars ${isDense ? 'chart-bars--dense' : ''}`}
            style={{ gridTemplateColumns: `repeat(${visibleSeries.length}, minmax(0, 1fr))` }}
          >
            {visibleSeries.map((day) => {
              const isToday = day.date === todayDate;
              const isActive = activeDay && day.date === activeDay.date;
              const totalMb = Number(day.total_mb || 0);
              const barHeightPct = totalMb > 0 ? Math.max(2, Math.min(100, (totalMb / chartMax) * 100)) : 0;

              return (
                <button
                  type="button"
                  key={day.date}
                  className={`chart-bar-track ${isActive ? 'active' : ''}`}
                  onMouseEnter={() => setSelectedDate(day.date)}
                  onFocus={() => setSelectedDate(day.date)}
                  onClick={() => setSelectedDate(day.date)}
                  aria-label={`${fmtLongDay(day.date, isToday)}: ${fmtMB(totalMb)}`}
                >
                  {totalMb > 0 && (
                    <div
                      className="chart-bar-stack"
                      style={{ height: `${barHeightPct}%` }}
                    >
                      {devices.map((dev, idx) => {
                        const val = Number(day.by_device?.[dev.device_key] || 0);
                        if (val <= 0) return null;
                        const segPct = (val / totalMb) * 100;
                        return (
                          <div
                            key={dev.device_key}
                            className="chart-bar-seg"
                            style={{
                              height: `${segPct}%`,
                              background: DEVICE_COLORS[idx % DEVICE_COLORS.length],
                            }}
                            title={`${dev.device_name}: ${fmtMB(val)}`}
                          />
                        );
                      })}
                    </div>
                  )}
                </button>
              );
            })}
          </div>
        </div>

        <div
          className={`chart-x-labels ${isDense ? 'chart-x-labels--dense' : ''}`}
          style={{ gridTemplateColumns: `repeat(${visibleSeries.length}, minmax(0, 1fr))` }}
        >
          {visibleSeries.map((day, idx) => {
            const isToday = day.date === todayDate;
            const isActive = activeDay && day.date === activeDay.date;
            const showLabel =
              !isDense || isToday || (idx % 5 === 0 && idx < visibleSeries.length - 2);
            return (
              <button
                type="button"
                key={day.date}
                className={`chart-x-label ${isToday ? 'today' : ''} ${isActive ? 'active' : ''} ${
                  showLabel ? '' : 'chart-x-label--hidden'
                }`}
                onClick={showLabel ? () => setSelectedDate(day.date) : undefined}
                tabIndex={showLabel ? 0 : -1}
                aria-hidden={!showLabel}
              >
                {showLabel ? fmtShortDay(day.date, isToday) : ''}
              </button>
            );
          })}
        </div>

        {activeDay && (
          <div className="chart-detail">
            <div className="chart-detail-head">
              <strong>{fmtLongDay(activeDay.date, activeDay.date === todayDate)}</strong>
              <span className="chart-detail-total">{fmtMB(activeDay.total_mb)}</span>
            </div>
            <div className="chart-detail-items">
              {devices.map((dev, idx) => {
                const val = Number(activeDay.by_device?.[dev.device_key] || 0);
                return (
                  <span className="chart-legend-item" key={dev.device_key}>
                    <span
                      className="chart-swatch"
                      style={{ background: DEVICE_COLORS[idx % DEVICE_COLORS.length] }}
                    />
                    <span className="chart-legend-name">{dev.device_name}:</span>
                    <strong>{fmtMB(val)}</strong>
                  </span>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
