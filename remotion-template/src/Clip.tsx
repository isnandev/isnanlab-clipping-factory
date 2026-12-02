import React, {useMemo} from 'react';
import {
  AbsoluteFill,
  interpolate,
  OffthreadVideo,
  Sequence,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import {Caption, createTikTokStyleCaptions, TikTokPage} from '@remotion/captions';

export type ClipProps = {
  video: string;
  captions: Caption[];
  fps: number;
  durationInFrames: number;
  title: string;
  accent: string;
  upper: boolean;
  progressBar: boolean;
};

const FONT = '"Montserrat", "Arial Black", "Helvetica Neue", Arial, sans-serif';
// How long one caption "page" stays before switching (ms). Lower = fewer words per page.
const SWITCH_MS = 1200;

const CaptionPage: React.FC<{page: TikTokPage; accent: string; upper: boolean}> = ({page, accent, upper}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const absMs = page.startMs + (frame / fps) * 1000;
  const pop = spring({frame, fps, config: {damping: 200, stiffness: 400}, durationInFrames: 6});

  return (
    <AbsoluteFill style={{justifyContent: 'flex-end', alignItems: 'center', paddingBottom: 520}}>
      <div
        style={{
          fontFamily: FONT,
          fontWeight: 900,
          fontSize: 92,
          lineHeight: 1.1,
          textAlign: 'center',
          width: 920,
          whiteSpace: 'pre-wrap',
          transform: `scale(${interpolate(pop, [0, 1], [0.85, 1])})`,
          color: 'white',
          WebkitTextStroke: '14px black',
          paintOrder: 'stroke fill',
          textShadow: '0 6px 18px rgba(0,0,0,0.55)',
        }}
      >
        {page.tokens.map((t) => {
          const active = t.fromMs <= absMs && t.toMs > absMs;
          return (
            <span
              key={t.fromMs}
              style={{
                color: active ? accent : 'white',
                display: 'inline-block',
                transform: active ? 'scale(1.08)' : 'none',
              }}
            >
              {upper ? t.text.toUpperCase() : t.text}
            </span>
          );
        })}
      </div>
    </AbsoluteFill>
  );
};

const Title: React.FC<{text: string; upper: boolean}> = ({text, upper}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const enter = spring({frame, fps, config: {damping: 14}});
  const exit = interpolate(frame, [fps * 3.1, fps * 3.5], [1, 0], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  return (
    <AbsoluteFill style={{justifyContent: 'flex-start', alignItems: 'center', paddingTop: 230}}>
      <div
        style={{
          fontFamily: FONT,
          fontWeight: 900,
          fontSize: 62,
          lineHeight: 1.15,
          textAlign: 'center',
          maxWidth: 900,
          padding: '22px 34px',
          borderRadius: 22,
          background: 'white',
          color: '#111',
          boxShadow: '0 12px 40px rgba(0,0,0,0.35)',
          opacity: exit,
          transform: `scale(${interpolate(enter, [0, 1], [0.6, 1])})`,
        }}
      >
        {upper ? text.toUpperCase() : text}
      </div>
    </AbsoluteFill>
  );
};

const Progress: React.FC<{accent: string}> = ({accent}) => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useVideoConfig();
  return (
    <AbsoluteFill style={{justifyContent: 'flex-end'}}>
      <div style={{height: 12, width: `${(frame / durationInFrames) * 100}%`, background: accent}} />
    </AbsoluteFill>
  );
};

export const Clip: React.FC<ClipProps> = ({video, captions, title, accent, upper, progressBar}) => {
  const {fps} = useVideoConfig();
  const {pages} = useMemo(
    () => createTikTokStyleCaptions({captions, combineTokensWithinMilliseconds: SWITCH_MS}),
    [captions],
  );

  return (
    <AbsoluteFill style={{backgroundColor: 'black'}}>
      <OffthreadVideo src={staticFile(video)} />
      {pages.map((page, i) => {
        const next = pages[i + 1];
        const from = Math.round((page.startMs / 1000) * fps);
        const endMs = next ? Math.min(next.startMs, page.startMs + page.durationMs + 600) : page.startMs + page.durationMs;
        const len = Math.max(1, Math.round(((endMs - page.startMs) / 1000) * fps));
        return (
          <Sequence key={page.startMs} from={from} durationInFrames={len} layout="none">
            <CaptionPage page={page} accent={accent} upper={upper} />
          </Sequence>
        );
      })}
      {title ? (
        <Sequence durationInFrames={Math.round(fps * 3.5)} layout="none">
          <Title text={title} upper={upper} />
        </Sequence>
      ) : null}
      {progressBar ? <Progress accent={accent} /> : null}
    </AbsoluteFill>
  );
};
