"""Official lark-oapi adapter used by deterministic automation tasks."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict


class LarkSdkClient:
    def __init__(self, app_id: str, app_secret: str):
        try:
            import lark_oapi as lark
            from lark_oapi.api.bitable.v1 import AppTable, AppTableField, AppTableRecord, CreateAppTableFieldRequest, CreateAppTableRecordRequest, CreateAppTableRequest, CreateAppTableRequestBody, DeleteAppTableRecordRequest, ListAppTableFieldRequest, ListAppTableRecordRequest, ListAppTableRequest, UpdateAppTableRecordRequest
            from lark_oapi.api.im.v1 import CreateFileRequest, CreateFileRequestBody, CreateMessageRequest, CreateMessageRequestBody, ReplyMessageRequest, ReplyMessageRequestBody
        except ImportError as exc:
            raise RuntimeError("缺少 lark-oapi；请安装自动化层 requirements.txt") from exc
        self.lark = lark
        self.AppTableRecord = AppTableRecord
        self.AppTable = AppTable
        self.AppTableField = AppTableField
        self.CreateAppTableRequest = CreateAppTableRequest
        self.CreateAppTableRequestBody = CreateAppTableRequestBody
        self.ListAppTableRequest = ListAppTableRequest
        self.CreateAppTableFieldRequest = CreateAppTableFieldRequest
        self.ListAppTableFieldRequest = ListAppTableFieldRequest
        self.CreateAppTableRecordRequest = CreateAppTableRecordRequest
        self.DeleteAppTableRecordRequest = DeleteAppTableRecordRequest
        self.ListAppTableRecordRequest = ListAppTableRecordRequest
        self.UpdateAppTableRecordRequest = UpdateAppTableRecordRequest
        self.CreateMessageRequest = CreateMessageRequest
        self.CreateMessageRequestBody = CreateMessageRequestBody
        self.CreateFileRequest = CreateFileRequest
        self.CreateFileRequestBody = CreateFileRequestBody
        self.ReplyMessageRequest = ReplyMessageRequest
        self.ReplyMessageRequestBody = ReplyMessageRequestBody
        self.client = lark.Client.builder().app_id(app_id).app_secret(app_secret).build()

    def list_tables(self, app_token: str):
        response = self.client.bitable.v1.app_table.list(self.ListAppTableRequest.builder().app_token(app_token).page_size(100).build())
        self._ensure_success(response, "查询数据表")
        return [{"table_id": item.table_id, "name": item.name} for item in (response.data.items or [])]

    def create_table(self, app_token: str, name: str) -> str:
        table = self.AppTable.builder().name(name).build()
        body = self.CreateAppTableRequestBody.builder().table(table).build()
        response = self.client.bitable.v1.app_table.create(self.CreateAppTableRequest.builder().app_token(app_token).request_body(body).build())
        self._ensure_success(response, "创建数据表")
        return response.data.table_id

    def list_fields(self, app_token: str, table_id: str):
        response = self.client.bitable.v1.app_table_field.list(self.ListAppTableFieldRequest.builder().app_token(app_token).table_id(table_id).page_size(100).build())
        self._ensure_success(response, "查询字段")
        return [{"name": item.field_name, "field_id": item.field_id} for item in (response.data.items or [])]

    def create_field(self, app_token: str, table_id: str, name: str, field_type: str) -> None:
        type_code = 2 if field_type == "number" else 1
        field = self.AppTableField.builder().field_name(name).type(type_code).build()
        response = self.client.bitable.v1.app_table_field.create(self.CreateAppTableFieldRequest.builder().app_token(app_token).table_id(table_id).request_body(field).build())
        self._ensure_success(response, "创建字段")

    @staticmethod
    def _ensure_success(response: Any, operation: str) -> None:
        if not response.success():
            msg = getattr(response, "msg", "") or getattr(response, "message", "")
            request_id = getattr(response, "request_id", "")
            raw = getattr(response, "raw", None)
            log_id = ""
            if raw is not None:
                try:
                    log_id = raw.headers.get("X-Tt-Logid") or raw.headers.get("X-Request-Id") or ""
                except Exception:
                    log_id = ""
            details = [f"code={response.code}"]
            if msg:
                details.append(f"msg={msg}")
            if request_id:
                details.append(f"request_id={request_id}")
            if log_id:
                details.append(f"log_id={log_id}")
            raise RuntimeError(f"飞书{operation}失败：" + "，".join(details))

    def upsert_pipeline_record(self, app_token: str, table_id: str, project_key: str, fields: Dict[str, Any]) -> str:
        request = self.ListAppTableRecordRequest.builder().app_token(app_token).table_id(table_id).page_size(500).build()
        response = self.client.bitable.v1.app_table_record.list(request)
        self._ensure_success(response, "查询多维表格")
        record_id = ""
        for record in response.data.items or []:
            record_fields = record.fields or {}
            if record_fields.get("项目键") == project_key or record_fields.get("项目名称") == project_key:
                record_id = record.record_id
                break
        record = self.AppTableRecord.builder().fields(fields).build()
        if record_id:
            update = self.UpdateAppTableRecordRequest.builder().app_token(app_token).table_id(table_id).record_id(record_id).request_body(record).build()
            self._ensure_success(self.client.bitable.v1.app_table_record.update(update), "更新多维表格")
            return record_id
        create = self.CreateAppTableRecordRequest.builder().app_token(app_token).table_id(table_id).request_body(record).build()
        created = self.client.bitable.v1.app_table_record.create(create)
        self._ensure_success(created, "创建多维表格记录")
        return created.data.record.record_id

    def send_card(self, chat_id: str, card: Dict[str, Any]) -> None:
        request = self.CreateMessageRequest.builder().receive_id_type("chat_id").request_body(
            self.CreateMessageRequestBody.builder().receive_id(chat_id).msg_type("interactive").content(json.dumps(card, ensure_ascii=False)).build()
        ).build()
        self._ensure_success(self.client.im.v1.message.create(request), "发送卡片")

    def send_text(self, chat_id: str, text: str) -> None:
        request = self.CreateMessageRequest.builder().receive_id_type("chat_id").request_body(
            self.CreateMessageRequestBody.builder().receive_id(chat_id).msg_type("text").content(json.dumps({"text": text}, ensure_ascii=False)).build()
        ).build()
        self._ensure_success(self.client.im.v1.message.create(request), "发送消息")

    def send_file(self, chat_id: str, file_path: Path) -> str:
        with file_path.open("rb") as file:
            body = self.CreateFileRequestBody.builder().file_type("stream").file_name(file_path.name).file(file).build()
            upload = self.client.im.v1.file.create(self.CreateFileRequest.builder().request_body(body).build())
        self._ensure_success(upload, "上传文件")
        file_key = getattr(upload.data, "file_key", "")
        request = self.CreateMessageRequest.builder().receive_id_type("chat_id").request_body(
            self.CreateMessageRequestBody.builder().receive_id(chat_id).msg_type("file").content(json.dumps({"file_key": file_key}, ensure_ascii=False)).build()
        ).build()
        self._ensure_success(self.client.im.v1.message.create(request), "发送文件")
        return file_key

    def reply_text(self, message_id: str, text: str) -> None:
        request = self.ReplyMessageRequest.builder().message_id(message_id).request_body(
            self.ReplyMessageRequestBody.builder().msg_type("text").content(json.dumps({"text": text}, ensure_ascii=False)).build()
        ).build()
        self._ensure_success(self.client.im.v1.message.reply(request), "回复消息")

    def reply_card(self, message_id: str, card: Dict[str, Any]) -> None:
        request = self.ReplyMessageRequest.builder().message_id(message_id).request_body(
            self.ReplyMessageRequestBody.builder().msg_type("interactive").content(json.dumps(card, ensure_ascii=False)).build()
        ).build()
        self._ensure_success(self.client.im.v1.message.reply(request), "回复卡片")

    def delete_all_records_by_filter(self, app_token: str, table_id: str, project_name: str) -> None:
        """Delete all records in a table matching the given project name.

        Used by the dashboard material detail table for full-refresh sync.
        """
        request = self.ListAppTableRecordRequest.builder().app_token(app_token).table_id(table_id).page_size(500).build()
        response = self.client.bitable.v1.app_table_record.list(request)
        self._ensure_success(response, "查询记录列表")
        for record in (response.data.items or []):
            if (record.fields or {}).get("项目名称") == project_name:
                try:
                    from lark_oapi.api.bitable.v1 import DeleteAppTableRecordRequest as DelReq
                    del_request = DelReq.builder().app_token(app_token).table_id(table_id).record_id(record.record_id).build()
                    self.client.bitable.v1.app_table_record.delete(del_request)
                except Exception:
                    pass

    def list_records_by_project(self, app_token: str, table_id: str, project_name: str):
        """Return records whose 项目名称 equals project_name."""
        request = self.ListAppTableRecordRequest.builder().app_token(app_token).table_id(table_id).page_size(500).build()
        response = self.client.bitable.v1.app_table_record.list(request)
        self._ensure_success(response, "查询记录列表")
        records = []
        for record in (response.data.items or []):
            fields = record.fields or {}
            if fields.get("项目名称") == project_name:
                records.append({"record_id": record.record_id, "fields": fields})
        return records

    def update_record(self, app_token: str, table_id: str, record_id: str, fields: dict) -> None:
        record = self.AppTableRecord.builder().fields(fields).build()
        request = self.UpdateAppTableRecordRequest.builder().app_token(app_token).table_id(table_id).record_id(record_id).request_body(record).build()
        self._ensure_success(self.client.bitable.v1.app_table_record.update(request), "更新记录")

    def delete_record(self, app_token: str, table_id: str, record_id: str) -> None:
        request = self.DeleteAppTableRecordRequest.builder().app_token(app_token).table_id(table_id).record_id(record_id).build()
        self._ensure_success(self.client.bitable.v1.app_table_record.delete(request), "删除记录")

    def create_record(self, app_token: str, table_id: str, fields: dict) -> str:
        """Create a single record in the target table. Returns record_id."""
        record = self.AppTableRecord.builder().fields(fields).build()
        create = self.CreateAppTableRecordRequest.builder().app_token(app_token).table_id(table_id).request_body(record).build()
        created = self.client.bitable.v1.app_table_record.create(create)
        self._ensure_success(created, "创建记录")
        return created.data.record.record_id
