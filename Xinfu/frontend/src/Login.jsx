import React, { useRef, useState } from "react";
import { Alert, Button, Modal, PasswordInput, Stack, TextInput } from "@mantine/core";
import { ArrowRight, CircleAlert, LockKeyhole, UserRound } from "lucide-react";
import { authApi } from "./api";
import { createRoot } from "react-dom/client";
import ClinicalDesign from "./ClinicalDesign";
import "./login.css";

export function mountLogin(container, props) {
  const root = createRoot(container);
  root.render(<Login {...props}/>);
  return () => root.unmount();
}

function Login({ onLogin, onClose, onTrial, initialError }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [visible, setVisible] = useState(false);
  const [error, setError] = useState(initialError || "");
  const [loading, setLoading] = useState(false);
  const submitting = useRef(false);

  async function submit(event) {
    event.preventDefault();
    const account = username.trim();
    if (!account || !password || submitting.current) return;
    submitting.current = true;
    setError("");
    setLoading(true);
    try {
      await onLogin(await authApi.login(account, password));
    } catch (err) {
      setError(err.status === 401 ? "账号或密码不正确" : err.status === 429
        ? "尝试次数较多，请稍后再试。" : "暂时无法登录，请稍后重试。");
    } finally {
      submitting.current = false;
      setLoading(false);
    }
  }

  return <ClinicalDesign><Modal opened onClose={onClose} title="登录信肤" centered size={420} radius="md"
    classNames={{content:"public-signin"}}
    closeButtonProps={{"aria-label":"关闭登录"}}>
      <form autoComplete="on" onSubmit={submit} aria-busy={loading}>
        <Stack gap={18}>
          <TextInput id="signin-account" name="username" label="账号" autoComplete="username" autoCapitalize="none" data-autofocus
            placeholder="输入账号" size="md" leftSection={<UserRound size={17} aria-hidden="true"/>}
            value={username} onChange={event => {setUsername(event.currentTarget.value); setError("");}} disabled={loading} required withAsterisk={false}/>
          <PasswordInput id="signin-password" name="password" label="密码" autoComplete="current-password" autoCapitalize="none"
            placeholder="输入密码" size="md" leftSection={<LockKeyhole size={17} aria-hidden="true"/>}
            value={password} onChange={event => {setPassword(event.currentTarget.value); setError("");}} disabled={loading} required withAsterisk={false}
            visible={visible} onVisibilityChange={setVisible} visibilityToggleFocusable
            visibilityToggleButtonProps={{"aria-label":visible ? "隐藏密码" : "显示密码","aria-pressed":visible}}/>
          {error && <Alert color="red" variant="light" icon={<CircleAlert size={18}/>} role="alert">{error}</Alert>}
          <Button type="submit" size="md" loading={loading}
            aria-label={loading ? "正在验证账号" : undefined} disabled={!username.trim() || !password}
            rightSection={<ArrowRight size={17} aria-hidden="true"/>}>
            {loading ? "正在验证账号" : "进入工作台"}
          </Button>
          <Button type="button" size="md" variant="default" disabled={loading} onClick={onTrial}>立即体验</Button>
        </Stack>
      </form>
    </Modal></ClinicalDesign>;
}
