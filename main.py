"""阿里云百炼 ASR 语音转文字（STT）提供商渠道插件。

插件加载时注册「阿里云百炼 ASR」提供商适配器，使其出现在 AstrBot WebUI
的「服务提供商 → 添加 → 语音转文字」列表中，从而将阿里云百炼的 ASR 能力
接入 AstrBot 的语音转文字（STT）体系。
"""

import importlib
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from astrbot.api import logger
from astrbot.api.star import Context, Star
from astrbot.core import astrbot_config
from astrbot.core.config.default import CONFIG_METADATA_2
from astrbot.core.utils.astrbot_path import get_astrbot_temp_path

from .provider.constants import (
    BAILIAN_ASR_DEFAULT_CONFIG,
    BAILIAN_ASR_PROVIDER_TYPE,
    BAILIAN_ASR_ROUTE_STATUS,
    BAILIAN_ASR_ROUTE_TRANSCRIBE,
    BAILIAN_ASR_TEMPLATE_NAME,
)


class DashScopeBailianASRPlugin(Star):
    """阿里云百炼 ASR 语音转文字提供商渠道插件。"""

    def __init__(self, context: Context) -> None:
        super().__init__(context)
        self.context = context
        # 注册 Web Chat 语音转文字相关的 Web API
        context.register_web_api(
            BAILIAN_ASR_ROUTE_TRANSCRIBE,
            self._transcribe_audio,
            ["POST"],
            "Web Chat 语音转文字（阿里云百炼 ASR）",
        )
        context.register_web_api(
            BAILIAN_ASR_ROUTE_STATUS,
            self._asr_status,
            ["GET"],
            "查询阿里云百炼 ASR 是否可用",
        )

    async def initialize(self) -> None:
        """插件初始化：注册提供商适配器、注入配置模板、加载已有实例。"""
        self._unregister_stale_adapter()
        try:
            self._import_adapter()
        except Exception as e:
            logger.error(f"导入阿里云百炼 ASR 适配器失败：{e}")
            raise
        self._inject_config_template()
        await self._load_unloaded_providers()

    async def terminate(self) -> None:
        """插件卸载：移除配置模板并终止本渠道的提供商实例。"""
        self._remove_config_template()
        provider_manager = self.context.provider_manager
        for inst in list(provider_manager.stt_provider_insts):
            if getattr(inst.meta(), "type", None) == BAILIAN_ASR_PROVIDER_TYPE:
                try:
                    await provider_manager.terminate_provider(inst.meta().id)
                except Exception as e:
                    logger.error(f"终止阿里云百炼 ASR 提供商失败：{e}")

    def _import_adapter(self) -> None:
        """导入适配器模块并触发 register_provider_adapter 注册。

        先移除 sys.modules 中的旧模块缓存，确保模块顶层代码（含装饰器）
        被重新执行。这既覆盖首次加载，也覆盖插件热重载场景。
        """
        adapter_module_name = f"{__package__}.provider.dashscope_bailian_asr"
        sys.modules.pop(adapter_module_name, None)
        importlib.import_module(adapter_module_name)

    def _unregister_stale_adapter(self) -> None:
        """清理旧的适配器注册，避免插件热重载时重复注册报错。"""
        try:
            from astrbot.core.provider import register as provider_register

            provider_register.provider_cls_map.pop(BAILIAN_ASR_PROVIDER_TYPE, None)
            provider_register.provider_registry[:] = [
                item
                for item in provider_register.provider_registry
                if item.type != BAILIAN_ASR_PROVIDER_TYPE
            ]
        except Exception as e:
            logger.debug(f"清理阿里云百炼 ASR 旧注册失败：{e}")

    def _inject_config_template(self) -> None:
        """向 WebUI 提供商配置模板中注入本渠道的模板。"""
        try:
            config_template = CONFIG_METADATA_2["provider_group"]["metadata"][
                "provider"
            ]["config_template"]
            config_template[BAILIAN_ASR_TEMPLATE_NAME] = BAILIAN_ASR_DEFAULT_CONFIG
        except Exception as e:
            logger.error(f"注入阿里云百炼 ASR 配置模板失败：{e}")

    def _remove_config_template(self) -> None:
        """移除插件注入的配置模板。"""
        try:
            config_template = CONFIG_METADATA_2["provider_group"]["metadata"][
                "provider"
            ]["config_template"]
            config_template.pop(BAILIAN_ASR_TEMPLATE_NAME, None)
        except Exception as e:
            logger.debug(f"移除阿里云百炼 ASR 配置模板失败：{e}")

    async def _load_unloaded_providers(self) -> None:
        """加载已配置但尚未加载的本渠道提供商实例。

        覆盖「AstrBot 运行中安装/启用插件，且配置中已存在该渠道提供商」的场景。
        启动阶段（provider 管理器尚未初始化，inst_map 为空）不做处理，
        避免与 provider_manager.initialize() 的正常流程重复加载。
        """
        provider_manager = self.context.provider_manager
        if not provider_manager.inst_map and not provider_manager.stt_provider_insts:
            return  # provider 管理器尚未初始化（处于启动阶段）
        for provider_config in astrbot_config.get("provider", []):
            if provider_config.get("type") != BAILIAN_ASR_PROVIDER_TYPE:
                continue
            if not provider_config.get("enable", False):
                continue
            provider_id = provider_config.get("id")
            if provider_id in provider_manager.inst_map:
                continue
            try:
                await provider_manager.load_provider(provider_config)
                logger.info(f"已加载阿里云百炼 ASR 提供商 {provider_id}。")
            except Exception as e:
                logger.error(f"加载阿里云百炼 ASR 提供商 {provider_id} 失败：{e}")

    def _find_bailian_provider(self):
        """查找已加载的阿里云百炼 ASR STT 提供商实例。

        仅匹配本插件注册的 dashscope_bailian_asr 类型实例，
        与全局 provider_stt_settings 默认 STT 相互独立，互不影响。

        Returns:
            ProviderDashScopeBailianASR 实例；未配置/未启用时返回 None。
        """
        for inst in self.context.provider_manager.stt_provider_insts:
            if getattr(inst.meta(), "type", None) == BAILIAN_ASR_PROVIDER_TYPE:
                return inst
        return None

    async def _transcribe_audio(self):
        """Web Chat 语音转文字接口（POST）。

        接收 multipart 上传的音频（字段名 audio），使用阿里云百炼 ASR
        转写为文字后返回。

        Returns:
            JSONResponse，成功时 data 形如 {"text": "..."}；失败时返回错误响应。
        """
        from astrbot.api.web import error_response, json_response, request

        files = await request.files()
        audio_file = files.get("audio")
        if audio_file is None:
            return error_response("缺少音频文件（multipart 字段名应为 audio）。")
        provider = self._find_bailian_provider()
        if provider is None:
            return error_response(
                "尚未配置阿里云百炼 ASR 提供商，请先在「服务提供商 → 语音转文字」中添加并启用。",
            )
        try:
            data = await audio_file.read()
            if not data:
                return error_response("音频文件为空。")
            suffix = Path(audio_file.filename or "").suffix or ".wav"
            with TemporaryDirectory(
                prefix="bailian_asr_", dir=get_astrbot_temp_path()
            ) as temp_dir:
                audio_path = Path(temp_dir) / f"audio{suffix}"
                audio_path.write_bytes(data)
                text = await provider.get_text(str(audio_path))
            if not text:
                return error_response("未能识别到任何文字。")
            return json_response({"status": "ok", "data": {"text": text}})
        except Exception as e:
            logger.error(f"阿里云百炼 ASR 转写失败：{e}", exc_info=True)
            return error_response(f"语音转文字失败：{e}")

    async def _asr_status(self):
        """查询阿里云百炼 ASR 是否可用（GET）。

        Returns:
            JSONResponse，形如 {"available": bool, "model": str | None}。
        """
        from astrbot.api.web import json_response

        provider = self._find_bailian_provider()
        return json_response(
            {
                "available": provider is not None,
                "model": provider.get_model() if provider else None,
            },
        )
