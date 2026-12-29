import React, { useEffect, useRef, useState } from "react";
import { ActionIcon, FloatingWindow, ThemeIcon } from "@mantine/core";
import { GripHorizontal, Maximize2, MessageCircle, Minimize2, MoveDiagonal, X } from "lucide-react";
import "./case-assistant.css";

const EDGE = 14;
const ARROWS = {ArrowLeft:[-1, 0], ArrowRight:[1, 0], ArrowUp:[0, -1], ArrowDown:[0, 1]};
const DIMENSIONS = {initialWidth:560, initialHeight:700, minWidth:344, minHeight:385, maxWidth:970, maxHeight:1000};
const INITIAL_POSITION = {right:EDGE, bottom:EDGE};

export default function CaseAssistantWindow({ open, onClose, children }) {
  const [expanded, setExpanded] = useState(false);
  const windowRef = useRef(null);
  const moveRef = useRef(null);
  const previousPosition = useRef(null);
  const setPosition = useRef(null);

  useEffect(() => {
    if (open) moveRef.current?.focus({preventScroll:true});
  }, [open]);

  useEffect(() => {
    if (!open || expanded || !previousPosition.current) return;
    const frame = requestAnimationFrame(() => {
      setPosition.current?.(previousPosition.current);
      previousPosition.current = null;
    });
    return () => cancelAnimationFrame(frame);
  }, [expanded, open]);

  function toggleSize() {
    if (!expanded) {
      const {left, top} = windowRef.current.getBoundingClientRect();
      previousPosition.current = {left, top};
    }
    setExpanded(value => !value);
  }

  function keyboardMove(event) {
    const direction = ARROWS[event.key];
    if (!direction || expanded) return;
    event.preventDefault();
    const rect = windowRef.current.getBoundingClientRect();
    const step = event.shiftKey ? 32 : 8;
    setPosition.current?.({left:rect.left + direction[0] * step, top:rect.top + direction[1] * step});
  }

  return <FloatingWindow ref={windowRef} setPositionRef={setPosition}
    id="case-assistant-window" className="case-assistant-window" zIndex={51}
    role="dialog" aria-labelledby="case-assistant-title" hidden={!open} data-expanded={expanded}
    enabled={open && !expanded} dimensions={DIMENSIONS} initialPosition={INITIAL_POSITION}
    constrainOffset={EDGE} dragHandleSelector="[data-window-drag]" excludeDragHandleSelector="[data-no-drag]"
    onKeyDown={event => {
      if (event.key === "Escape" && !event.defaultPrevented && !event.nativeEvent.isComposing) {
        event.stopPropagation();
        onClose();
      }
    }}>
    <header className="case-assistant-window-header" data-window-drag>
      <button type="button" ref={moveRef} className="case-assistant-move"
        aria-label={expanded ? "病例助手标题栏" : "移动病例助手，支持方向键"} onKeyDown={keyboardMove}>
        <ThemeIcon size={30} radius={9} variant="filled" className="case-assistant-brand"><MessageCircle size={16}/></ThemeIcon>
        <span id="case-assistant-title">病例助手</span>
      </button>
      {!expanded && <GripHorizontal className="case-assistant-grip" size={16} aria-hidden="true"/>}
      <div className="case-assistant-window-actions" data-no-drag>
        <ActionIcon variant="subtle" aria-label={expanded ? "还原窗口" : "最大化窗口"} onClick={toggleSize}>
          {expanded ? <Minimize2 size={17}/> : <Maximize2 size={17}/>}
        </ActionIcon>
        <ActionIcon variant="subtle" aria-label="收起病例助手" onClick={onClose}><X size={19}/></ActionIcon>
      </div>
    </header>
    {children}
    {!expanded && <FloatingWindow.ResizeHandle aria-label="调整病例助手大小，支持方向键" className="case-assistant-resize">
      <MoveDiagonal size={14}/>
    </FloatingWindow.ResizeHandle>}
  </FloatingWindow>;
}
