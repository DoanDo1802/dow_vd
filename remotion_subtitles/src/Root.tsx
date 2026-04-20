import React from 'react';
import {Composition} from 'remotion';
import {SubtitleBurnComposition} from './SubtitleBurnComposition';
import type {SubtitleBurnProps} from './types';

const defaultProps: SubtitleBurnProps = {
  videoPath: '',
  width: 1080,
  height: 1920,
  fps: 30,
  durationInFrames: 30,
  segments: [],
  style: {
    fontFamily: 'Montserrat, Arial, sans-serif',
    fontSize: 19,
    lineHeight: 1.25,
    bottomMargin: 30,
    cardBg: '#FFE600',
    textColor: '#000000',
    cardOpacity: 0.95,
    paddingX: 28,
    paddingY: 10,
    borderRadius: 16,
  },
};

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="SubtitleBurnComposition"
      component={SubtitleBurnComposition}
      width={defaultProps.width}
      height={defaultProps.height}
      fps={defaultProps.fps}
      durationInFrames={defaultProps.durationInFrames}
      defaultProps={defaultProps}
      calculateMetadata={({props}) => ({
        width: props.width,
        height: props.height,
        fps: props.fps,
        durationInFrames: props.durationInFrames,
      })}
    />
  );
};