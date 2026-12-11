import { test } from "node:test";
import assert from "node:assert/strict";
import {
  actions,
  validLength,
  uploadWasDefinitelyRejected,
} from "../src/policy.ts";
import type { Context, Ticket } from "../src/types.ts";
const owner: Context = {
  organization_id: "org",
  membership_id: "owner",
  roles: ["employee"],
};
const handler: Context = {
  ...owner,
  membership_id: "handler",
  roles: ["handler"],
};
const admin: Context = { ...owner, membership_id: "admin", roles: ["admin"] };
const ticket = {
  status: "resolved",
  submitted_by_membership_id: "owner",
  assigned_to_membership_id: "handler",
} as Ticket;
test("Only the submitter sees confirmation and reopen actions", () => {
  assert.equal(actions(ticket, owner).close, true);
  assert.equal(actions(ticket, owner).reopen, true);
  assert.equal(actions(ticket, admin).close, false);
  assert.equal(actions(ticket, handler).reopen, false);
});
test("Processing follows role and assignee, while closed tickets expose no write action", () => {
  const active = { ...ticket, status: "in_progress" } as Ticket;
  assert.equal(actions(active, handler).resolve, true);
  assert.equal(actions(active, owner).resolve, false);
  assert.equal(
    actions(active, { ...handler, membership_id: "another" }).resolve,
    false,
  );
  assert.equal(actions(active, admin).assign, true);
  for (const role of [owner, handler, admin])
    assert.equal(
      Object.values(actions({ ...ticket, status: "closed" }, role)).some(
        Boolean,
      ),
      false,
    );
});
test("Unicode code points and trimmed whitespace match backend length rules", () => {
  assert.equal(validLength("  😀😀😀😀😀  ", 5, 5), true);
  assert.equal(validLength("     ", 1, 2000), false);
  assert.equal(validLength("标题", 5, 80), false);
});

test("Unknown upload outcomes retain their identity across retries", () => {
  for (const [status, message] of [
    [0, "timeout"],
    [503, "unavailable"],
    [409, "资源正在被更新"],
    [409, "上传标识已用于其他内容"],
    [403, "角色已变更"],
    [404, "not found"],
  ] as const) {
    assert.equal(uploadWasDefinitelyRejected(status, message), false);
  }
  assert.equal(uploadWasDefinitelyRejected(422, "格式不正确"), true);
  assert.equal(uploadWasDefinitelyRejected(413, "超过大小"), true);
  assert.equal(
    uploadWasDefinitelyRejected(409, "文档已更新，请刷新后重试"),
    true,
  );
});
