import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import constraints from "../src/api/constraints.json";
import { MeasurementForm } from "../src/diary/MeasurementForm";
import i18n from "../src/locales";
test("ошибка сохранения и смена языка сохраняют полный черновик без storage", async () => {
  await i18n.changeLanguage("ru");
  const user = userEvent.setup();
  const submit = vi.fn(async () => false);
  render(<MeasurementForm initial={{ date: "2026-10-30", period: "am", pef: 480,
      comment: "", symptoms: { cough: false, breathlessness: false, wheezing: false, chest_tightness: false }, timezone: "UTC" }} disabled={false} submit={submit} close={() => { }}/>);
  await user.clear(screen.getByLabelText("ПСВ, л/мин"));
  await user.type(screen.getByLabelText("ПСВ, л/мин"), "500");
  await user.click(screen.getByText("Добавить подробности"));
  await user.type(screen.getByLabelText("Комментарий"), "Синтетический черновик 🌿");
  await user.click(screen.getByRole("button", { name: "Сохранить измерение" }));
  await waitFor(() => expect(submit).toHaveBeenCalledOnce());
  await i18n.changeLanguage("en");
  expect(screen.getByLabelText("PEF, L/min")).toHaveValue("500");
  expect(screen.getByLabelText("Comment")).toHaveValue("Синтетический черновик 🌿");
  expect(JSON.stringify(localStorage) + JSON.stringify(sessionStorage)).not.toContain("черновик");
});
test("пустая или дробная ПСВ не превращается в число, emoji считаются кодовыми точками", async () => {
  await i18n.changeLanguage("ru");
  const user = userEvent.setup();
  const submit = vi.fn(async () => true);
  render(<MeasurementForm initial={{ date: "2026-10-30", period: "am", pef: 480,
      comment: "", symptoms: { cough: false, breathlessness: false, wheezing: false, chest_tightness: false }, timezone: "UTC" }} disabled={false} submit={submit} close={() => { }}/>);
  await user.clear(screen.getByLabelText("ПСВ, л/мин"));
  await user.type(screen.getByLabelText("ПСВ, л/мин"), "4.5");
  await user.click(screen.getByRole("button", { name: "Сохранить измерение" }));
  expect(submit).not.toHaveBeenCalled();
  expect(screen.getByRole("alert")).toBeVisible();
});
test("местная полночь учитывает DST, календарные строки не сдвигаются", async () => {
  const { midnightDelay, relative } = await import("../src/diary/calendar");
  // В день перехода на зимнее время в Берлине до следующей полуночи 25 часов.
  const before = Date.parse("2026-10-24T22:00:00Z");
  expect(midnightDelay("Europe/Berlin", before)).toBeGreaterThanOrEqual(25 * 3600000);
  expect(midnightDelay("Europe/Berlin", before)).toBeLessThan(25 * 3600000 + 1000);
  expect(relative("2028-02-29", "year")).toEqual({ start: "2027-03-01", end: "2028-02-29" });
  expect(relative("2026-01-01", "seven")).toEqual({ start: "2025-12-26", end: "2026-01-01" });
});
test("две недели включают текущую дату и ещё 13 календарных дней", async () => {
  const { adjacentPeriod, relative } = await import("../src/diary/calendar");
  const today = "2026-01-07";
  const current = relative(today, "fourteen");
  expect(current).toEqual({ start: "2025-12-25", end: today });
  const earlier = adjacentPeriod(current, -1, today);
  expect(earlier).toEqual({ start: "2025-12-11", end: "2025-12-24" });
  expect(adjacentPeriod(earlier!, 1, today)).toEqual(current);
});
test("редактирование отправляет только поля ввода, без ID и ревизии исходника", async () => {
  await i18n.changeLanguage("ru");
  const user = userEvent.setup();
  const submit = vi.fn(async (_value: import("../src/diary/MeasurementForm").MeasurementInput) => true);
  const initial = { id: "synthetic-id", revision: 1, date: "2026-10-29", period: "am" as const, pef: 480,
    comment: "", symptoms: { cough: false, breathlessness: false, wheezing: false, chest_tightness: false }, timezone: "UTC" };
  render(<MeasurementForm initial={initial} disabled={false} submit={submit} close={() => { }}/>);
  await user.click(screen.getByRole("button", { name: "Сохранить измерение" }));
  await waitFor(() => expect(submit).toHaveBeenCalledOnce());
  expect(submit.mock.calls[0]?.[0]).not.toHaveProperty("id");
  expect(submit.mock.calls[0]?.[0]).not.toHaveProperty("revision");
});

test("годовой пресет включает текущий календарный месяц и 11 предыдущих", async () => {
  const {relative}=await import("../src/diary/calendar");
  expect(relative("2026-10-30","year")).toEqual({start:"2025-11-01",end:"2026-10-30"});
});

test('соседний период сохраняет календарную длину, DST/leap и границы без обрезания',async()=>{
  const {adjacentPeriod}=await import('../src/diary/calendar');
  expect(adjacentPeriod({start:'2026-10-26',end:'2026-11-01'},-1,'2026-11-01')).toEqual({start:'2026-10-19',end:'2026-10-25'});
  expect(adjacentPeriod({start:'2026-10-19',end:'2026-10-25'},1,'2026-11-01')).toEqual({start:'2026-10-26',end:'2026-11-01'});
  expect(adjacentPeriod({start:'2026-10-26',end:'2026-11-01'},1,'2026-11-01')).toBeNull();
  expect(adjacentPeriod({start:'2010-01-01',end:'2010-01-07'},-1,'2026-11-01')).toBeNull();
  expect(adjacentPeriod({start:'2028-02-28',end:'2028-02-29'},1,'2028-03-02')).toEqual({start:'2028-03-01',end:'2028-03-02'});
  // 1827 дней допустимы не в любом пятилетии: соседнее окно не обрезается.
  expect(adjacentPeriod({start:'2016-01-01',end:'2020-12-31'},1,'2026-11-01')).toBeNull();
});

test("неожиданный JSON успешного HTTP-ответа не подтверждает мутацию", async () => {
  const {authApi, UnknownOperation}=await import("../src/api/auth");
  const unknown=vi.fn();
  let writes=0;
  vi.stubGlobal("fetch",vi.fn(async(input:RequestInfo|URL)=>{
    const url=input instanceof Request ? input.url : String(input);
    if(url.endsWith("/permits")) return new Response(JSON.stringify({operation_id:"synthetic-id",permit:"synthetic-permit",expires_at:"2026-10-30T12:00:00Z"}));
    writes++;
    return new Response("{}");
  }));
  const api=authApi(()=>"synthetic-csrf",unknown,"synthetic-account");
  await expect(api.createMeasurement({date:"2026-10-29",period:"am",pef:480,comment:"",symptoms:{cough:false,breathlessness:false,wheezing:false,chest_tightness:false},timezone:"UTC"})).rejects.toBeInstanceOf(UnknownOperation);
  expect(writes).toBe(1);
  expect(unknown).toHaveBeenCalledOnce();
  vi.unstubAllGlobals();
});

test("изменённые параметры предупреждают об уходе со страницы", async () => {
  const {ComparisonForm}=await import("../src/diary/ComparisonForm");
  await i18n.changeLanguage("ru");
  const user=userEvent.setup();
  render(<ComparisonForm initial={{revision:0,settings:{birth_date:null,sex:null,height:null,personal_pef:null,mode:"personal"},
    comparison:{mode:"personal",basis:null,basis_display:null,percent:null,percent_display:null,zone:null,unavailable:"parameters_missing",method_version:null},last_personal_pef:null}} disabled={false} preview={vi.fn()} apply={vi.fn()} close={()=>{}} />);
  await user.type(screen.getByLabelText("Лучшая личная ПСВ, л/мин"),"600");
  const event=new Event("beforeunload",{cancelable:true});
  window.dispatchEvent(event);
  expect(event.defaultPrevented).toBe(true);
});

test("счётчик считает исходный черновик и проверяет предел из контракта", async () => {
  await i18n.changeLanguage("ru");
  const user = userEvent.setup();
  const raw = "\nЯ 🌿\n";
  const limit = constraints.comment.maxCodePoints;
  const submit = vi.fn(async (_value: import("../src/diary/MeasurementForm").MeasurementInput) => false);
  render(<MeasurementForm initial={{ date: "2026-10-30", period: "am", pef: 480,
    comment: raw, symptoms: { cough: false, breathlessness: false, wheezing: false, chest_tightness: false }, timezone: "UTC" }} disabled={false} submit={submit} close={() => { }}/>);
  const field = screen.getByLabelText("Комментарий");
  const save = screen.getByRole("button", { name: "Сохранить измерение" });
  expect(field).toHaveValue(raw);
  expect(field).toHaveAccessibleDescription(`5 из ${limit}`);

  const atLimit = "🌿".repeat(limit);
  const overLimit = atLimit + "я";
  fireEvent.change(field, { target: { value: overLimit } });
  expect(field).toHaveAccessibleDescription(`${limit + 1} из ${limit}`);
  await user.click(save);
  expect(await screen.findByRole("alert")).toHaveTextContent(`не более ${limit} символов`);
  expect(submit).not.toHaveBeenCalled();
  expect(field).toHaveValue(overLimit);

  fireEvent.change(field, { target: { value: atLimit } });
  await waitFor(() => expect(field).toHaveAccessibleDescription(`${limit} из ${limit}`));
  await user.click(save);
  await waitFor(() => expect(submit).toHaveBeenCalledOnce());
  expect(submit.mock.calls[0]?.[0].comment).toBe(atLimit);
  expect(field).toHaveValue(atLimit);
});

test("черновик с пустыми строками отправляется без нормализации на клиенте", async () => {
  await i18n.changeLanguage("ru");
  const user = userEvent.setup();
  const raw = "\nПервый\n\n\n \t\nВторой\n";
  const submit = vi.fn(async (_value: import("../src/diary/MeasurementForm").MeasurementInput) => false);
  render(<MeasurementForm initial={{ date: "2026-10-30", period: "am", pef: 480,
    comment: raw, symptoms: { cough: false, breathlessness: false, wheezing: false, chest_tightness: false }, timezone: "UTC" }} disabled={false} submit={submit} close={() => { }}/>);
  await user.click(screen.getByRole("button", { name: "Сохранить измерение" }));
  await waitFor(() => expect(submit).toHaveBeenCalledOnce());
  expect(submit.mock.calls[0]?.[0].comment).toBe(raw);
  expect(screen.getByLabelText("Комментарий")).toHaveValue(raw);
});

test("last personal PEF only fills the input and the review shows both bases", async () => {
  const {ComparisonForm}=await import("../src/diary/ComparisonForm");
  await i18n.changeLanguage("ru");
  const user=userEvent.setup();
  const blank={mode:null,basis:null,basis_display:null,zone:null,percent:null,percent_display:null,
    method_version:null,unavailable:null};
  const settings={mode:"none" as const,birth_date:"1980-01-01",sex:"male" as const,height:178,personal_pef:null};
  const review={expected_revision:3,confirmation:"test",previous:blank,
    proposed:{...blank,mode:"personal" as const,basis:540,basis_display:"540"}};
  const preview=vi.fn().mockResolvedValue(review);
  const apply=vi.fn();
  render(<ComparisonForm initial={{revision:3,settings,comparison:blank,last_personal_pef:540}}
    disabled={false} preview={preview} apply={apply} close={()=>{}}/>);
  await user.selectOptions(screen.getByLabelText("Режим сравнения"),"personal");
  const input=screen.getByLabelText("Лучшая личная ПСВ, л/мин");
  expect(input).toHaveValue("");
  await user.click(screen.getByRole("button",{name:"Использовать последнее значение - 540 л/мин"}));
  expect(input).toHaveValue("540");
  expect(preview).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button",{name:"Проверить изменения"}));
  expect(await screen.findByText("Лучшая личная ПСВ: 540 л/мин")).toBeVisible();
  expect(preview).toHaveBeenCalledWith(3,{...settings,mode:"personal",personal_pef:540});
  expect(apply).not.toHaveBeenCalled();
});
