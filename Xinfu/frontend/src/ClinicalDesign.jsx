import React from "react";
import { Button, createTheme, MantineProvider } from "@mantine/core";
import "@mantine/core/styles.layer.css";

const theme = createTheme({
  fontFamily: "var(--font-body)",
  fontFamilyMonospace: "var(--font-outlier, ui-monospace), monospace",
  headings: { fontFamily: "var(--font-display)" },
  defaultRadius: "sm",
  radius: { sm: "6px", md: "10px" },
  primaryColor: "xinfu",
  primaryShade: 6,
  autoContrast: true,
  respectReducedMotion: true,
  colors: {
    xinfu: ["#fff6ec", "#ffebd7", "#ffd4ae", "#ffbf88", "#ffac69", "#ff9651", "#fc6b33", "#cb5826", "#a3431e", "#783319"],
  },
  components: {
    Button: Button.extend({
      vars: (_, props) => {
        if ((props.color && props.color !== "xinfu") || (props.variant && props.variant !== "filled")) {
          return {};
        }
        return { root: {
          "--button-bg": "var(--color-accent)",
          "--button-color": "var(--color-accent-ink)",
          "--button-hover": "var(--button-primary-hover, var(--color-accent))",
          "--button-hover-color": "var(--color-accent-ink)",
        } };
      },
    }),
  },
});

export default function ClinicalDesign({children}) {
  return <MantineProvider theme={theme} forceColorScheme="light">{children}</MantineProvider>;
}
