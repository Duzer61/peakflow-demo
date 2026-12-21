import { StrictMode } from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { ReportPanel } from "../src/diary/ReportPanel";
import { ApiError } from "../src/api/auth";
import i18n from "../src/locales";

Object.defineProperty(HTMLDialogElement.prototype,"showModal",{configurable:true,value:function(this:HTMLDialogElement){this.setAttribute("open","");}});
Object.defineProperty(HTMLDialogElement.prototype,"close",{configurable:true,value:function(this:HTMLDialogElement){this.removeAttribute("open");}});
test("PDF: default on, отказ с числом сохраняет имя и позволяет выключить комментарии", async () => {
  await i18n.changeLanguage("ru");
  const user = userEvent.setup();
  const create = vi.fn().mockRejectedValue(new ApiError("report_comments_limit", null, 100001));
  const api = { reportCurrent: vi.fn().mockRejectedValue(new ApiError("resource_not_found")), createReport: create };
  render(<ReportPanel api={api} range={{start:"2026-10-23",end:"2026-10-29",timezone:"UTC"}} detail="periods"
    name="Псевдоним" active={true} disabled={false} count={1} expire={vi.fn()} resolved={0} pending={false}
    execute={async (action:()=>Promise<unknown>)=>{await action();return true;}} />);
  await user.click(screen.getByRole("button",{name:"Настроить отчёт"}));
  expect(screen.getByLabelText("Включить комментарии")).toBeChecked();
  await user.clear(screen.getByLabelText("Имя в отчёте"));
  await user.type(screen.getByLabelText("Имя в отчёте"),"Разовое имя");
  await user.click(screen.getByRole("button",{name:"Сформировать PDF"}));
  await waitFor(()=>expect(screen.getByRole("alert")).toHaveTextContent("100001"));
  expect(screen.getByLabelText("Имя в отчёте")).toHaveValue("Разовое имя");
  await user.click(screen.getByLabelText("Включить комментарии"));
  expect(screen.getByLabelText("Включить комментарии")).not.toBeChecked();
  expect(create).toHaveBeenCalledOnce();
});

test("PDF: закрытие возвращает фокус кнопке отчёта",async()=>{
  await i18n.changeLanguage("ru");
  const user=userEvent.setup();
  const api={reportCurrent:vi.fn().mockRejectedValue(new ApiError("resource_not_found")),createReport:vi.fn()};
  render(<ReportPanel api={api} range={{start:"2026-10-23",end:"2026-10-29",timezone:"UTC"}} detail="periods" name={null}
    active={true} disabled={false} count={1} expire={vi.fn()} resolved={0} pending={false} execute={async()=>true}/>);
  const trigger=screen.getByRole("button",{name:"Настроить отчёт"});
  await user.click(trigger);
  await user.click(screen.getByRole("button",{name:"Закрыть"}));
  expect(trigger).toHaveFocus();
});

test("PDF: quick excludes comments; reopening resets draft to current screen", async()=>{
  await i18n.changeLanguage("ru");
  const user=userEvent.setup();
  const create=vi.fn().mockRejectedValue(new ApiError("report_empty"));
  const props={api:{reportCurrent:vi.fn().mockRejectedValue(new ApiError("resource_not_found")),createReport:create},
    range:{start:"2026-10-23",end:"2026-10-29",timezone:"UTC"},detail:"periods" as const,name:"Первое",
    active:true,disabled:false,count:1,expire:vi.fn(),resolved:0,pending:false,
    execute:async(action:()=>Promise<unknown>)=>{await action();return true;}};
  const view=render(<ReportPanel {...props}/>);
  await user.click(screen.getByRole("button",{name:"Быстрый отчёт"}));
  expect(create.mock.calls[0]![0]).toMatchObject({include_comments:false,detail:"periods"});
  await user.click(screen.getByRole("button",{name:"Изменить настройки"}));
  expect(screen.getByLabelText("Включить комментарии")).not.toBeChecked();
  await user.click(screen.getByRole("button",{name:"Закрыть"}));
  view.rerender(<ReportPanel {...props} range={{...props.range,start:"2026-10-01"}} detail="days" appearance="bars" name="Второе"/>);
  await user.click(screen.getByRole("button",{name:"Настроить отчёт"}));
  expect(screen.getByLabelText("Включить комментарии")).toBeChecked();
  expect(screen.getByLabelText("Начало периода PDF")).toHaveValue("2026-10-01");
  expect(screen.getByLabelText("Имя в отчёте")).toHaveValue("Второе");
  await user.click(screen.getByRole("button",{name:"Сформировать PDF"}));
  expect(create.mock.calls[1]![0]).toMatchObject({include_comments:true,detail:"days",appearance:"bars"});
});

test("PDF: manual date matrix, monthly preference and exact drilldown", async()=>{
  await i18n.changeLanguage("ru");
  const user=userEvent.setup();
  const create=vi.fn().mockRejectedValue(new ApiError("report_empty"));
  const api={reportCurrent:vi.fn().mockRejectedValue(new ApiError("resource_not_found")),createReport:create};
  render(<ReportPanel api={api} range={{start:"2026-10-01",end:"2026-10-07",timezone:"UTC"}} detail="periods" preference="days" appearance="bars" name={null}
    active disabled={false} count={1} expire={vi.fn()} resolved={0} pending={false} execute={async action=>{await action();return true;}}/>);
  await user.click(screen.getByRole("button",{name:"Настроить отчёт"}));
  await user.click(screen.getByRole("button",{name:"Сформировать PDF"}));
  expect(create.mock.calls.at(-1)![0]).toMatchObject({detail:"periods",appearance:"bars"});
  expect(screen.getByRole("button",{name:"По месяцам"})).toBeDisabled();
  const {fireEvent}=await import("@testing-library/react");
  fireEvent.change(screen.getByLabelText("Конец периода PDF"),{target:{value:"2026-10-31"}});
  await user.click(screen.getByRole("button",{name:"По месяцам"}));
  for(const [end,detail] of [["2026-10-08","periods"],["2026-10-10","periods"],["2026-10-14","periods"],["2026-10-15","days"],["2026-10-30","days"],["2026-10-31","months"],["2026-10-07","periods"],["2026-10-31","months"]]) {
    fireEvent.change(screen.getByLabelText("Конец периода PDF"),{target:{value:end}});
    await user.click(screen.getByRole("button",{name:"Сформировать PDF"}));
    expect(create.mock.calls.at(-1)![0]).toMatchObject({detail,appearance:"bars"});
  }
  await user.click(screen.getByRole("button",{name:"Авто"}));
  for(const [end,detail] of [["2026-10-07","periods"],["2026-10-08","periods"],["2026-10-10","periods"],["2026-10-14","periods"],["2026-10-15","days"],["2026-12-29","days"],["2026-12-30","months"]]){
    fireEvent.change(screen.getByLabelText("Конец периода PDF"),{target:{value:end}});
    await user.click(screen.getByRole("button",{name:"Сформировать PDF"}));
    expect(create.mock.calls.at(-1)![0]).toMatchObject({detail,appearance:"bars"});
  }
});

test("PDF: last ready remains outside form while a new job fails; download never creates",async()=>{
  await i18n.changeLanguage("en");
  const user=userEvent.setup();
  const file={id:"ready-1",state:"ready" as const,accepted_at:"2026-10-29T11:59:00Z",ready_at:"2026-10-29T12:00:00Z",
    ready_utc_offset_seconds:-14400,available_until:new Date(Date.now()+3600000).toISOString(),error_code:null};
  const legacy={...file,id:"legacy",ready_utc_offset_seconds:null};
  const fileTimestamp="2026-10-29_08-00-00";
  const filename="PikDnevnik-report_2026-10-29_08-00-00.pdf";
  const api={reportCurrent:vi.fn().mockResolvedValue({...file,id:"failed-2",state:"failed",available:[file,legacy],error_code:"report_timeout"}),createReport:vi.fn(),
    downloadReport:vi.fn().mockResolvedValue({blob:new Blob(["PDF"]),fileTimestamp})};
  URL.createObjectURL=vi.fn().mockReturnValue("blob:test");URL.revokeObjectURL=vi.fn();
  const names:string[]=[];
  const click=vi.spyOn(HTMLAnchorElement.prototype,"click").mockImplementation(function(this:HTMLAnchorElement){names.push(this.download);});
  render(<ReportPanel api={api} range={{start:"2026-10-01",end:"2026-10-07",timezone:"Asia/Tokyo"}} detail="periods" name={null}
    active disabled={false} count={1} expire={vi.fn()} resolved={0} pending={false} execute={async()=>true}/>);
  const button=await screen.findByRole("button",{name:"Download PDF"});
  expect(button.parentElement).toHaveTextContent("08:00:00");
  await user.click(button);
  expect(names).toEqual([filename]);
  expect(api.createReport).not.toHaveBeenCalled();
  expect(screen.queryByText(/passed to your browser/)).toBeNull();
  await user.click(screen.getByRole("button",{name:"Configure report"}));
  expect(screen.getByText("This name will appear only in the PDF.")).toBeVisible();
  const downloads=screen.getAllByRole("button",{name:"Download PDF"});
  expect(downloads).toHaveLength(3);
  expect(downloads[2]!.parentElement).toHaveTextContent("12:00:00 UTC");
  await user.click(downloads[1]!);
  expect(names).toEqual([filename,filename]);
  api.downloadReport.mockRejectedValueOnce(new Error("synthetic network failure"));
  await user.click(downloads[1]!);
  expect(screen.getByRole("alert")).toHaveTextContent("Download failed");
  click.mockRestore();
});

test("PDF: a ready download is restored on mount under StrictMode",async()=>{
  await i18n.changeLanguage("en");
  const ready={id:"ready",state:"ready" as const,accepted_at:new Date().toISOString(),ready_at:new Date().toISOString(),
    ready_utc_offset_seconds:0,available_until:new Date(Date.now()+3600000).toISOString(),error_code:null};
  const api={reportCurrent:vi.fn().mockResolvedValue({...ready,available:[ready]}),createReport:vi.fn()};
  render(<StrictMode><ReportPanel api={api} range={{start:"2026-10-01",end:"2026-10-07",timezone:"UTC"}}
    detail="periods" name={null} active disabled={false} count={1} expire={vi.fn()} resolved={0}
    pending={false} execute={async()=>true}/></StrictMode>);
  expect(await screen.findByRole("button",{name:"Download PDF"})).toBeVisible();
});

test("PDF: a stale status read cannot unlock creation after admission",async()=>{
  const {act}=await import("@testing-library/react");
  await i18n.changeLanguage("en");
  const user=userEvent.setup();
  const status={id:"new",state:"queued",accepted_at:new Date().toISOString(),ready_at:null,available_until:null,error_code:null};
  let resolveRead:(value:unknown)=>void=()=>{};
  const initial=new Promise(resolve=>{resolveRead=resolve;});
  const api={reportCurrent:vi.fn().mockReturnValueOnce(initial).mockResolvedValue({...status,available:[]}),createReport:vi.fn().mockResolvedValue(status)};
  render(<ReportPanel api={api} range={{start:"2026-10-01",end:"2026-10-07",timezone:"UTC"}} detail="periods" name={null}
    active disabled={false} count={1} expire={vi.fn()} resolved={0} pending={false} execute={async action=>{await action();return true;}}/>);
  await user.click(screen.getByRole("button",{name:"Quick report"}));
  await act(async()=>resolveRead({...status,id:"old",state:"failed",available:[]}));
  expect(screen.getByRole("status")).toHaveTextContent("Waiting to generate");
  expect(screen.getByRole("button",{name:"Quick report"})).toBeDisabled();
});

test("PDF: ready expires while settings are closed",async()=>{
  const {act}=await import("@testing-library/react");
  await i18n.changeLanguage("en");
  vi.useFakeTimers();
  try {
    const ready={id:"ready",state:"ready" as const,accepted_at:new Date().toISOString(),ready_at:new Date().toISOString(),available_until:new Date(Date.now()+1000).toISOString(),error_code:null};
    const api={reportCurrent:vi.fn().mockResolvedValue({...ready,available:[ready]}),createReport:vi.fn()};
    await act(async()=>{render(<ReportPanel api={api} range={{start:"2026-10-01",end:"2026-10-07",timezone:"UTC"}} detail="periods" name={null}
      active disabled={false} count={1} expire={vi.fn()} resolved={0} pending={false} execute={async()=>true}/>);});
    expect(screen.getByRole("button",{name:"Download PDF"})).toBeVisible();
    await act(async()=>{vi.advanceTimersByTime(2000);});
    expect(screen.queryByRole("button",{name:"Download PDF"})).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent("Download expired");
  }finally{vi.useRealTimers();}
});

test("PDF: status refresh and reauthentication preserve the open draft",async()=>{
  await i18n.changeLanguage("en");
  const user=userEvent.setup();
  const api={reportCurrent:vi.fn().mockRejectedValue(new ApiError("resource_not_found")),createReport:vi.fn()};
  const props={api,range:{start:"2026-10-01",end:"2026-10-07",timezone:"UTC"},detail:"days" as const,name:"Profile",
    active:true,disabled:false,count:1,expire:vi.fn(),resolved:0,pending:false,execute:async()=>true};
  const view=render(<ReportPanel {...props}/>);
  await user.click(screen.getByRole("button",{name:"Configure report"}));
  await user.clear(screen.getByLabelText("Report name"));
  await user.type(screen.getByLabelText("Report name"),"Draft survives");
  view.rerender(<ReportPanel {...props} active={false} name="New profile" range={{...props.range,start:"2026-10-02"}}/>);
  const queued={id:"job",state:"queued",accepted_at:new Date().toISOString(),ready_at:null,available_until:null,error_code:null,available:[]};
  api.reportCurrent.mockResolvedValue(queued);
  view.rerender(<ReportPanel {...props} name="New profile" range={{...props.range,start:"2026-10-02"}} resolved={1}/>);
  await waitFor(()=>expect(screen.getAllByRole("status")[0]).toHaveTextContent("Waiting to generate"));
  const statuses=screen.getAllByRole("status");
  expect(statuses).toHaveLength(2);
  for (const status of statuses) {
    expect(status.querySelector('.report-queue-dots')).toHaveAttribute('aria-hidden','true');
    expect(status.querySelectorAll('.report-queue-dots > span')).toHaveLength(3);
  }
  expect(screen.getByLabelText("Report name")).toHaveValue("Draft survives");
  expect(screen.getByLabelText("PDF start date")).toHaveValue("2026-10-01");
  expect(screen.getByRole("button",{name:"Generate PDF"})).toBeDisabled();
  api.reportCurrent.mockResolvedValue({...queued,state:"rendering"});
  view.rerender(<ReportPanel {...props} name="New profile" range={{...props.range,start:"2026-10-02"}} resolved={2}/>);
  await waitFor(()=>expect(screen.getAllByRole("status")[0]).not.toHaveTextContent("Waiting to generate"));
  for (const status of screen.getAllByRole("status")) {
    expect(status.querySelector('.report-queue-dots')).not.toBeInTheDocument();
  }
});

test("PDF: ready status and highlight disappear only after a successful download",async()=>{
  await i18n.changeLanguage("en");
  const user=userEvent.setup();
  const ready={id:"ready",state:"ready" as const,accepted_at:"2026-10-29T12:00:00Z",
    ready_at:"2026-10-29T12:00:00Z",available_until:"2099-01-01T00:00:00Z",
    error_code:null,downloaded:false};
  const api={reportCurrent:vi.fn().mockResolvedValue({...ready,available:[ready]}),createReport:vi.fn(),
    downloadReport:vi.fn().mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValue({blob:new Blob(["PDF"]),filename:"synthetic.pdf"}),
    acknowledgeReport:vi.fn().mockResolvedValue({...ready,downloaded:true})};
  vi.stubGlobal("URL",Object.assign(class extends URL {},{createObjectURL:vi.fn().mockReturnValue("blob:test"),revokeObjectURL:vi.fn()}));
  const click=vi.spyOn(HTMLAnchorElement.prototype,"click").mockImplementation(()=>{});
  try {
    render(<ReportPanel api={api} range={{start:"2026-10-23",end:"2026-10-29",timezone:"UTC"}}
      detail="periods" name={null} active disabled={false} count={1} expire={vi.fn()}
      resolved={0} pending={false} execute={async()=>true}/>);
    const button=await screen.findByRole("button",{name:"Download PDF"});
    expect(screen.getByRole("status")).toHaveTextContent("PDF ready");
    expect(button).toHaveClass("report-download-unread");
    expect(button).not.toHaveClass("report-download-pulse");
    await user.click(button);
    expect(button).toHaveClass("report-download-unread");
    expect(screen.getByRole("status")).toHaveTextContent("PDF ready");
    expect(api.acknowledgeReport).not.toHaveBeenCalled();
    await user.click(button);
    await waitFor(()=>expect(button).not.toHaveClass("report-download-unread"));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(button).toBeEnabled();
    expect(api.acknowledgeReport).toHaveBeenCalledWith(ready.id);
  }finally{click.mockRestore();vi.unstubAllGlobals();}
});

test.each([
  ["ru","Быстрый отчёт","91","Достигнут лимит по отчетам. Новый отчёт можно будет создать 5 ноября в 14:39:56."],
  ["en","Quick report","91","Report limit reached. You can create another report on November 5 at 14:39:56."],
  ["ru","Быстрый отчёт","not-a-number","Достигнут лимит по отчетам."],
])("PDF: quota message %s with Retry-After %s",async(language,quick,retry,message)=>{
  await i18n.changeLanguage(language);
  const user=userEvent.setup();
  const clock=vi.spyOn(Date,"now").mockReturnValue(Date.parse("2026-11-05T11:38:25Z"));
  const api={reportCurrent:vi.fn().mockRejectedValue(new ApiError("resource_not_found")),
    createReport:vi.fn().mockRejectedValue(new ApiError("report_rate_limited",retry))};
  try {
    render(<ReportPanel api={api} range={{start:"2026-10-23",end:"2026-10-29",timezone:"Europe/Moscow"}}
      detail="periods" name={null} active disabled={false} count={1} expire={vi.fn()}
      resolved={0} pending={false} execute={async(action)=>{await action();return true;}}/>);
    await user.click(screen.getByRole("button",{name:quick}));
    expect(await screen.findByRole("alert")).toHaveTextContent(message);
  } finally {clock.mockRestore();}
});
