"""ComfyTV 节点定义：素材 → 分镜 → 生成 → 拼接 → 口型 → 成片"""
import os

import engine as E


class ComfyTV_Assets:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "人物": (E.person_choices(),),
                "产品": (E.product_choices(),),
                "场景": (E.scene_choices(),),
                "音色": (E.voice_choices(),),
                "字幕": (E.captions_choices(),),
            }
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING", "STRING", "STRING")
    RETURN_NAMES = ("人物", "产品", "场景", "音色", "字幕")
    FUNCTION = "run"
    CATEGORY = "ComfyTV"

    def run(self, 人物, 产品, 场景, 音色, 字幕):
        return (人物, 产品, 场景, 音色, 字幕)


class ComfyTV_Shots:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "人物": ("STRING", {"default": "elder_default"}),
                "产品": ("STRING", {"default": "fu_hanging"}),
                "场景": ("STRING", {"default": "corridor_fu"}),
                "音色": ("STRING", {"default": "elder_vo_final"}),
                "字幕": ("STRING", {"default": "default_fu"}),
                "底板模式": (["复用已有底板", "自动判断", "重新生成"], {"default": "复用已有底板"}),
                "交付方式": (["云端成片", "本地剪映工程", "两者都要"], {"default": "云端成片"}),
                "任务名": ("STRING", {"default": "node"}),
            }
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("配置路径",)
    FUNCTION = "run"
    CATEGORY = "ComfyTV"

    def run(self, 人物, 产品, 场景, 音色, 字幕, 底板模式, 交付方式, 任务名):
        mode_map = {"复用已有底板": "reuse", "自动判断": "auto", "重新生成": "generate"}
        render_map = {"云端成片": "cloud_final", "本地剪映工程": "local_draft", "两者都要": "both"}
        path = E.build_shots(人物, 产品, 场景, 音色, 字幕,
                             mode_map.get(底板模式, "reuse"),
                             render_map.get(交付方式, "cloud_final"),
                             name=任务名)
        return (path,)


class ComfyTV_Prepare:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "配置路径": ("STRING", {"default": ""}),
                "底板模式": (["复用", "自动", "生成"], {"default": "复用"}),
            }
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("已解析配置",)
    FUNCTION = "run"
    CATEGORY = "ComfyTV"

    def run(self, 配置路径, 底板模式):
        cfg = E.resolved(配置路径)
        mode = {"复用": "reuse", "自动": "auto", "生成": "generate"}.get(底板模式, "reuse")
        E.step_plate(cfg, mode)
        return (cfg,)


class ComfyTV_Generate:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"配置路径": ("STRING", {"default": ""})}}

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("报告", "配置路径")
    FUNCTION = "run"
    CATEGORY = "ComfyTV"

    def run(self, 配置路径):
        report = E.step_generate(配置路径)
        return (report, 配置路径)


class ComfyTV_Assemble:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "配置路径": ("STRING", {"default": ""}),
                "输入视频": ("STRING", {"default": ""}),
                "放大1080p": (["否", "是"], {"default": "否"}),
            }
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("视频路径",)
    FUNCTION = "run"
    CATEGORY = "ComfyTV"

    def run(self, 配置路径, 输入视频, 放大1080p):
        video = E.step_assemble(配置路径, 输入视频, 放大1080p == "是")
        return (video,)


class ComfyTV_LipSync:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "配置路径": ("STRING", {"default": ""}),
                "输入视频": ("STRING", {"default": ""}),
            }
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("口型精修视频",)
    FUNCTION = "run"
    CATEGORY = "ComfyTV"

    def run(self, 配置路径, 输入视频):
        video = E.step_lipsync(配置路径, 输入视频)
        return (video,)


class ComfyTV_Render:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "配置路径": ("STRING", {"default": ""}),
                "输入视频": ("STRING", {"default": ""}),
                "BGM路径": ("STRING", {"default": ""}),
            }
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("成片路径",)
    FUNCTION = "run"
    CATEGORY = "ComfyTV"

    def run(self, 配置路径, 输入视频, BGM路径):
        out = E.step_render(配置路径, 输入视频, BGM路径)
        return (out,)


NODE_CLASS_MAPPINGS = {
    "ComfyTV_Assets": ComfyTV_Assets,
    "ComfyTV_Shots": ComfyTV_Shots,
    "ComfyTV_Prepare": ComfyTV_Prepare,
    "ComfyTV_Generate": ComfyTV_Generate,
    "ComfyTV_Assemble": ComfyTV_Assemble,
    "ComfyTV_LipSync": ComfyTV_LipSync,
    "ComfyTV_Render": ComfyTV_Render,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "ComfyTV_Assets": "ComfyTV ① 素材选择",
    "ComfyTV_Shots": "ComfyTV ② 分镜配置",
    "ComfyTV_Prepare": "ComfyTV ③ 资源准备",
    "ComfyTV_Generate": "ComfyTV ④ 逐镜生成",
    "ComfyTV_Assemble": "ComfyTV ⑤ 拼接组装",
    "ComfyTV_LipSync": "ComfyTV ⑥ 口型精修",
    "ComfyTV_Render": "ComfyTV ⑦ 成片输出",
}
