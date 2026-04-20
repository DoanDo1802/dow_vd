import React from 'react';
import {AbsoluteFill, OffthreadVideo, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import type {SubtitleBurnProps, SubtitleSegment} from './types';

const isActiveSegment = (frame: number, fps: number, segment: SubtitleSegment): boolean => {
  const t = frame / fps;
  return t >= segment.startSec && t <= segment.endSec;
};

export const SubtitleBurnComposition: React.FC<SubtitleBurnProps> = ({videoPath, segments, style}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const active = segments.find((seg) => isActiveSegment(frame, fps, seg));

  return (
    <AbsoluteFill>
      <OffthreadVideo src={staticFile(videoPath)} style={{width: '100%', height: '100%', zIndex: 0}} />
      {active ? (
        <AbsoluteFill
          style={{
            justifyContent: 'flex-end',
            alignItems: 'center',
            pointerEvents: 'none',
            paddingBottom: style.bottomMargin,
            zIndex: 20,
          }}
        >
          <div
            style={{
              fontFamily: style.fontFamily,
              fontSize: style.fontSize,
              lineHeight: style.lineHeight,
              backgroundColor: style.cardBg,
              color: style.textColor,
              opacity: style.cardOpacity,
              borderRadius: style.borderRadius,
              padding: `${style.paddingY}px ${style.paddingX}px`,
              textAlign: 'center',
              whiteSpace: 'pre-line',
              maxWidth: '86%',
              fontWeight: 800,
              boxShadow: '0 6px 18px rgba(0,0,0,0.35)',
              textShadow: '0 1px 1px rgba(255,255,255,0.25)',
              WebkitTextStroke: '1px rgba(0,0,0,0.28)',
              letterSpacing: '0.2px',
            }}
          >
            {active.text}
          </div>
        </AbsoluteFill>
      ) : null}
    </AbsoluteFill>
  );
};