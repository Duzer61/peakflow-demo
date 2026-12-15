import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { App } from "../src/app/App";
import i18n from "../src/locales";

const navigation = vi.hoisted(()=>({go:vi.fn()}));
vi.mock("react-router-dom", async importOriginal=>({
  ...await importOriginal<typeof import("react-router-dom")>(),
  useNavigate:()=>navigation.go,
}));
vi.mock("../src/diary/Diary",()=>({Diary:()=> <p>Diary route content</p>}));
vi.mock("../src/diary/ProfileSettings",()=>({ProfileSettings:()=>null}));
vi.mock("../src/admin/AdminPanel", () => ({ AdminPanel: () => <h2>Admin route content</h2> }));

test("profile view waits for route commit instead of persisting on a cancelled navigation",async()=>{
  await i18n.changeLanguage("ru");
  window.history.replaceState(null,"","/");
  sessionStorage.clear();
  navigation.go.mockReturnValue(new Promise(()=>{}));
  vi.stubGlobal("fetch",vi.fn(async()=>new Response(JSON.stringify({authenticated:true,
    profile:{id:"synthetic-account",email:"navigation@example.invalid",name:null,revision:1},
    csrf_token:"synthetic-csrf"}))));
  try{
    const user=userEvent.setup();
    render(<App/>);
    await screen.findByText("Diary route content");
    await user.click(screen.getByRole("button",{name:"Профиль"}));
    expect(navigation.go).toHaveBeenCalledWith("/account");
    // До завершения или при отмене перехода URL остаётся дневником.
    expect(screen.getByRole("heading",{name:"Мой дневник",level:2})).toBeVisible();
    expect(screen.queryByRole("heading",{name:"Профиль",level:2})).toBeNull();
  }finally{vi.unstubAllGlobals();}
});

test.each([
  ["/account", "ru", "Профиль", "ПикДневник - дневник пикфлоуметрии"],
  ["/admin", "ru", "Admin route content", "ПикДневник - дневник пикфлоуметрии"],
  ["/admin/users", "en", "Admin route content", "PikDnevnik - peak flow diary"],
])("показывает название дневника во вкладке %s (%s)", async (path, language, heading, title) => {
  await i18n.changeLanguage(language);
  window.history.replaceState(null, "", path);
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({
    authenticated: true,
    profile: { id: "synthetic-account", email: "navigation@example.invalid", name: null, revision: 1 },
    admin_role: "owner",
    csrf_token: "synthetic-csrf",
  }))));
  try {
    render(<App />);
    expect(await screen.findByRole("heading", { name: heading, level: 2 })).toBeVisible();
    expect(document.title).toBe(title);
  } finally {
    vi.unstubAllGlobals();
    window.history.replaceState(null, "", "/");
  }
});
