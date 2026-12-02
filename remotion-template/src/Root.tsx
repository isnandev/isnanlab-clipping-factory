import React from 'react';
import {Composition} from 'remotion';
import {Clip, ClipProps} from './Clip';

const defaults: ClipProps = {
  video: 'vertical.mp4',
  captions: [],
  fps: 30,
  durationInFrames: 300,
  title: '',
  accent: '#FFD400',
  upper: false,
  progressBar: true,
};

export const RemotionRoot: React.FC = () => (
  <Composition
    id="ClipFactory"
    component={Clip}
    width={1080}
    height={1920}
    fps={30}
    durationInFrames={300}
    defaultProps={defaults}
    calculateMetadata={({props}) => ({
      durationInFrames: props.durationInFrames,
      fps: props.fps,
    })}
  />
);
