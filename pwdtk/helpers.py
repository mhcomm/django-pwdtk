import importlib

from django.conf import settings


def _resolve_object_path(dotted_name):

    if isinstance(dotted_name, str):

        module_name, obj_name = dotted_name.rsplit(".", 1)
        module = importlib.import_module(module_name)
        return getattr(module, obj_name)

    return dotted_name


class PwdtkSettingsType(type):

    def __getattr__(cls, key):
        return getattr(settings, key)


if getattr(settings, 'PWDTK_CUSTOM_SETTINGS_CLS', None):
    _settings_type = _resolve_object_path(settings.PWDTK_CUSTOM_SETTINGS_CLS)
else:
    _settings_type = PwdtkSettingsType


class PwdtkSettings(metaclass=_settings_type):
    pass
