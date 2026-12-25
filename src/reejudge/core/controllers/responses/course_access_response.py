from __future__ import annotations

from rest_framework import serializers


class CourseAccessResponseSerializer(serializers.Serializer):
    course_id = serializers.CharField()
    is_enrolled = serializers.BooleanField()
    is_course_staff = serializers.BooleanField()
