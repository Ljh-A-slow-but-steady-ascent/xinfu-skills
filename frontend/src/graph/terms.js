export const KIND = {
  disease: "病种",
  phenotype: "表型",
  label: "数据集标签",
  category: "分类目录",
  group: "病种分组",
  directory: "主目录",
  passage: "正文片段",
  figure: "图版",
  table: "表格",
};
export const RELATION = {
  increased_risk: "发生风险升高",
  differential: "需鉴别",
  has_phenotype: "可见表型",
  specified_absence: "注释为缺如",
  has_annotation: "有注释",
  subclass_of: "属于",
  replaced_by: "术语替换",
  maps_to: "对应病种",
  includes: "训练类别包含",
  aggregate: "组内表型分布",
  directory_group: "目录分组",
};
export const DEFAULTS = { charge: 220, distance: 86, gravity: 5, density: 55 };
export const COLORS = {
  light: {
    // Pixi takes the sRGB equivalents of the light theme’s paper, rule, ink and selection.
    bg: 0xf5f1ea,
    line: 0xa6a29a,
    ink: 0x14110f,
    active: 0x773a24,
    disease: 0x38887d,
    phenotype: 0x6379ae,
    label: 0xa37d41,
    category: 0x867990,
    group: 0x497389,
    directory: 0x28495c,
    passage: 0x38887d,
    figure: 0x6379ae,
    table: 0xa37d41,
  },
  dark: {
    bg: 0x18222c,
    line: 0x7a909f,
    ink: 0xe8f1f4,
    active: 0x6ce2d5,
    disease: 0x7ac1bc,
    phenotype: 0xb29acf,
    label: 0xdbac72,
    category: 0x89a8c8,
    group: 0x86b8d1,
    directory: 0xbbdfe5,
    passage: 0x7ac1bc,
    figure: 0xb29acf,
    table: 0xdbac72,
  },
};
export const radius = (degree) =>
  Math.min(12, 3.5 + 1.15 * Math.sqrt(Math.max(0, degree || 0)));
