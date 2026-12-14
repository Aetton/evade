import { useState, type FormEvent } from "react";
import type { Api } from "./api";

export function AccountForm({api, own = false}: {api: Api; own?: boolean}) {
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    setBusy(true);
    try {
      await api.request(own ? "/me/password" : "/admin/accounts", "POST", {
        login: values.get("login"), password: values.get("password")
      });
      setMessage(own ? "Вход по паролю включён" : "Учётка создана · " + values.get("login"));
      form.reset();
    } catch (error) { setMessage(String(error)); }
    finally { setBusy(false); }
  }
  return <section className="detail-section">
    <h3>{own ? "Добавить вход по паролю для себя" : "Новый пользователь EvaDE"}</h3>
    <form className="settings-form" onSubmit={submit}>
      <label>Логин<input name="login" required autoComplete="off" maxLength={64}/></label>
      <label>Пароль · от 12 символов<input name="password" type="password" autoComplete="new-password" minLength={12} maxLength={256} required/></label>
      <button disabled={busy}>{own ? "Включить" : "Создать учётку"}</button>
      {message && <small role="status">{message}</small>}
    </form>
  </section>;
}
