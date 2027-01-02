from __future__ import annotations

from rest_framework import serializers


class HostCapabilitiesResponseSerializer(serializers.Serializer):
    host_name = serializers.CharField()
    supports_gradebook_sync = serializers.BooleanField()
    supports_problem_directory_sync = serializers.BooleanField()
    supports_subsection_sync = serializers.BooleanField()
    supports_exam_focus_lock = serializers.BooleanField()
