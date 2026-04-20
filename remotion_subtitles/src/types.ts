export type SubtitleSegment = {
  startSec: number;
  endSec: number;
  text: string;
};

export type SubtitleStyle = {
  fontFamily: string;
  fontSize: number;
  lineHeight: number;
  bottomMargin: number;
  cardBg: string;
  textColor: string;
  cardOpacity: number;
  paddingX: number;
  paddingY: number;
  borderRadius: number;
};

export type SubtitleBurnProps = {
  videoPath: string;
  width: number;
  height: number;
  fps: number;
  durationInFrames: number;
  segments: SubtitleSegment[];
  style: SubtitleStyle;
};