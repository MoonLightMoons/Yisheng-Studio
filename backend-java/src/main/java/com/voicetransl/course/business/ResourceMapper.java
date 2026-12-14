package com.voicetransl.course.business;

import org.apache.ibatis.annotations.*;

import java.util.List;
import java.util.Map;

@Mapper
public interface ResourceMapper {
    @Select("SELECT asset_id FROM vt_audio_group_item WHERE group_id=#{id} ORDER BY position")
    List<String> groupAssets(String id);

    @Delete("DELETE FROM vt_audio_group_item WHERE group_id=#{id}")
    int clearGroup(String id);

    @Insert(
            "INSERT INTO vt_audio_group_item(group_id,position,asset_id)"
                    + " VALUES(#{groupId},#{position},#{assetId})")
    int addGroupAsset(
            @Param("groupId") String groupId,
            @Param("position") int position,
            @Param("assetId") String assetId);

    @Select("SELECT COUNT(*) FROM vt_audio_group_item WHERE asset_id=#{id}")
    long assetReferences(String id);

    @Select(
            "SELECT workflow_id,version,draft_revision,graph_json,bindings_json,created_at FROM"
                    + " vt_workflow_version WHERE workflow_id=#{id} AND version=#{version}")
    Map<String, Object> version(@Param("id") String id, @Param("version") int version);

    @Select(
            "SELECT workflow_id,version,draft_revision,graph_json,bindings_json,created_at FROM"
                    + " vt_workflow_version WHERE workflow_id=#{id} ORDER BY version DESC LIMIT"
                    + " #{limit} OFFSET #{offset}")
    List<Map<String, Object>> versions(
            @Param("id") String id, @Param("limit") int limit, @Param("offset") int offset);

    @Select("SELECT COUNT(*) FROM vt_workflow_version WHERE workflow_id=#{id}")
    long versionCount(String id);

    @Select("SELECT COALESCE(MAX(version),0) FROM vt_workflow_version WHERE workflow_id=#{id}")
    int lastVersion(String id);

    @Select(
            "SELECT version FROM vt_workflow_version WHERE workflow_id=#{id} AND"
                    + " draft_revision=#{revision}")
    Integer revisionVersion(@Param("id") String id, @Param("revision") int revision);

    @Insert(
            "INSERT INTO"
                + " vt_workflow_version(workflow_id,version,draft_revision,graph_json,bindings_json,created_by)"
                + " VALUES(#{id},#{version},#{revision},#{graph},#{bindings},#{userId})")
    int publish(
            @Param("id") String id,
            @Param("version") int version,
            @Param("revision") int revision,
            @Param("graph") String graph,
            @Param("bindings") String bindings,
            @Param("userId") long userId);

    @Select("SELECT id FROM vt_workflow WHERE id=#{id} FOR UPDATE")
    String lockWorkflow(String id);

    @Select(
            "SELECT id FROM vt_project WHERE id=#{id} AND owner_user_id=#{owner} AND deleted=FALSE"
                    + " FOR UPDATE")
    String lockProject(@Param("id") String id, @Param("owner") long owner);
}
