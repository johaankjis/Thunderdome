// One shared palette. Every ramp runs shadow, mid, light, highlight.
import { hex, ramp } from './raster.mjs';

export const PAL = {
  red: ramp('#7a1226', '#b01c33', '#d8324a', '#f46a76'),
  glove: ramp('#8a1024', '#c41a34', '#ee3a4e', '#ff8c92'),
  fluff: ramp('#8d97b8', '#c3cbe0', '#eef1f8', '#ffffff'),
  cream: ramp('#a98a5c', '#d8be8a', '#f3e3b9', '#fff7df'),
  skin: ramp('#b0624c', '#dc8f70', '#f4b693', '#ffd6ba'),
  nose: ramp('#a8323c', '#d8525a', '#f07a7c', '#ffb0aa'),
  green: ramp('#0d3020', '#17603a', '#2a9150', '#5cc76e'),
  gold: ramp('#7c5014', '#b9882a', '#e9bb3c', '#ffe680'),
  blue: ramp('#0c2452', '#16408a', '#2862c4', '#5e98f0'),
  blueGlove: ramp('#0f2a6a', '#1c4cb0', '#3474e6', '#86b4ff'),
  fur: ramp('#3f2313', '#70401f', '#9c6032', '#c98d55'),
  muzzle: ramp('#9a7650', '#cfae82', '#eed6ae', '#fff0d2'),
  black: ramp('#0d0d14', '#1f1f2b', '#383849', '#6c6c84'),
  white: ramp('#8f96aa', '#c9cede', '#f2f3f8', '#ffffff'),
  wood: ramp('#2c1711', '#4c2a1a', '#703f23', '#985b30'),
  woodLight: ramp('#5a331d', '#84502b', '#aa6e3a', '#cf9450'),
  brass: ramp('#6a4310', '#a87420', '#dca634', '#ffe17a'),
  paper: ramp('#b89e6e', '#e2cf9f', '#f8ecc8', '#fffaea'),
  night: ramp('#0b1434', '#132456', '#1d3a7c', '#3a62b0'),
  purple: ramp('#35196a', '#5a2ea6', '#7c4ee2', '#ae90ff'),
  pink: ramp('#8a1458', '#c41e80', '#f04aa6', '#ff9ad0'),
  pine: ramp('#0a2a1c', '#12482c', '#1e6e3c', '#3a9a54'),
};

export const C = {
  out: hex('#1d0d14'),
  outBlue: hex('#0a1230'),
  white: hex('#ffffff'),
  ink: hex('#1d0d14'),
  tooth: hex('#fff6e6'),
  mouth: hex('#6a1020'),
  tongue: hex('#e2566a'),
  blush: hex('#f08c82'),
  star: hex('#ffe680'),
  starDark: hex('#e9a02c'),
  lace: hex('#f0c040'),
};
