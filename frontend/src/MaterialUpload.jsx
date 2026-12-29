import React, { useEffect, useState } from "react";
import { fetchBlob, request } from "./api";

export function UploadFileField({ label, accept }) {
  return <label>{label}<input required type="file" name="file" accept={accept} /></label>;
}

export function uploadMaterial(path, form, token) {
  const body = new FormData(form);
  for (const [key, value] of body) if (value === "") body.delete(key);
  return request(path, { method: "POST", body }, token);
}

export function LocalImage({ url, token, alt, bbox, className }) {
  const [state, setState] = useState(null);
  useEffect(() => {
    let live = true, objectUrl;
    if (!url) return;
    fetchBlob(url, token).then(blob => {
      if (live) {
        objectUrl = URL.createObjectURL(blob);
        setState({ url, src: objectUrl });
      }
    }).catch(() => { if (live) setState({ url, failed: true }); });
    return () => { live = false; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [url, token]);
  const current = state?.url === url ? state : null;
  if (!current?.src) return <span role="status">{current?.failed ? "图像读取失败" : "正在读取图像…"}</span>;
  const img = <img className={className} src={current.src} alt={alt} />;
  if (!bbox) return img;
  const [left, top, right, bottom] = bbox;
  return <div className="visit-source-image">{img}<span className="visit-source-mark" aria-label="已定位原文"
    style={{ left: left * 100 + "%", top: top * 100 + "%", width: (right - left) * 100 + "%", height: (bottom - top) * 100 + "%" }} /></div>;
}
