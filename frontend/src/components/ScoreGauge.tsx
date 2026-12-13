import React from 'react';

interface ScoreGaugeProps {
  score: number | null | undefined;
  size?: 'sm' | 'md' | 'lg';
  showLabel?: boolean;
}

export const ScoreGauge: React.FC<ScoreGaugeProps> = ({
  score,
  size = 'md',
  showLabel = false,
}) => {
  const numeric = typeof score === 'number' && !Number.isNaN(score) ? Math.round(score) : null;
  const clamped = numeric !== null ? Math.max(0, Math.min(100, numeric)) : 0;

  const getColor = (val: number | null) => {
    if (val === null) return { stroke: '#94a3b8', text: 'text-slate-500', bg: 'bg-slate-100 dark:bg-slate-800' };
    if (val >= 75) return { stroke: '#10b981', text: 'text-emerald-600 dark:text-emerald-400', bg: 'bg-emerald-50 dark:bg-emerald-950/40' };
    if (val >= 50) return { stroke: '#f59e0b', text: 'text-amber-600 dark:text-amber-400', bg: 'bg-amber-50 dark:bg-amber-950/40' };
    return { stroke: '#f43f5e', text: 'text-rose-600 dark:text-rose-400', bg: 'bg-rose-50 dark:bg-rose-950/40' };
  };

  const color = getColor(numeric);

  if (size === 'sm') {
    return (
      <span className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold ${color.bg} ${color.text}`}>
        {numeric !== null ? `${clamped}% match` : 'Unscored'}
      </span>
    );
  }

  const dim = size === 'lg' ? 76 : 52;
  const strokeWidth = size === 'lg' ? 6 : 5;
  const radius = (dim - strokeWidth) / 2;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference - (clamped / 100) * circumference;

  return (
    <div className="inline-flex items-center gap-2.5">
      <div className="relative inline-flex items-center justify-center" style={{ width: dim, height: dim }}>
        <svg className="-rotate-90" width={dim} height={dim}>
          <circle
            cx={dim / 2}
            cy={dim / 2}
            r={radius}
            strokeWidth={strokeWidth}
            fill="none"
            className="stroke-slate-200 dark:stroke-slate-800"
          />
          {numeric !== null && (
            <circle
              cx={dim / 2}
              cy={dim / 2}
              r={radius}
              strokeWidth={strokeWidth}
              fill="none"
              stroke={color.stroke}
              strokeDasharray={circumference}
              strokeDashoffset={offset}
              strokeLinecap="round"
              className="transition-all duration-500"
            />
          )}
        </svg>
        <span className={`absolute font-bold ${size === 'lg' ? 'text-base' : 'text-xs'} ${color.text}`}>
          {numeric !== null ? `${clamped}%` : '—'}
        </span>
      </div>
      {showLabel && (
        <div className="text-left">
          <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Match Score
          </div>
          <div className={`text-sm font-semibold ${color.text}`}>
            {numeric === null
              ? 'Not Scored'
              : clamped >= 80
                ? 'Strong Match'
                : clamped >= 60
                  ? 'Good Fit'
                  : clamped >= 40
                    ? 'Partial Fit'
                    : 'Stretch Role'}
          </div>
        </div>
      )}
    </div>
  );
};
