package com.voicetransl.course.business;

import static com.voicetransl.course.business.BusinessDtos.*;
import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.baomidou.mybatisplus.core.conditions.update.UpdateWrapper;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.voicetransl.course.common.ApiException;
import com.voicetransl.course.security.UserPrincipal;
import java.io.*;
import java.nio.file.*;
import java.security.*;
import java.util.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.*;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.multipart.MultipartFile;

@Service
public class BusinessService {
    private final ProjectMapper projects; private final AssetMapper assets; private final AudioGroupMapper groups;
    private final WorkflowMapper workflows; private final ExecutionMapper executions; private final ResourceMapper resources;
    private final ObjectMapper json; private final ExecutorClient executor; private final Path files;
    public BusinessService(ProjectMapper projects,AssetMapper assets,AudioGroupMapper groups,WorkflowMapper workflows,
            ExecutionMapper executions,ResourceMapper resources,ObjectMapper json,ExecutorClient executor,
            @Value("${app.storage.root:.local/assets}") String root) {
        this.projects=projects;this.assets=assets;this.groups=groups;this.workflows=workflows;
        this.executions=executions;this.resources=resources;this.json=json;this.executor=executor;
        files=Path.of(root).toAbsolutePath().normalize();
    }
    public static void admin(UserPrincipal u) { if(!"ADMIN".equals(u.role())) throw new ApiException(HttpStatus.FORBIDDEN,"FORBIDDEN","仅管理员可修改工作流"); }
    static ApiException missing() { return new ApiException(HttpStatus.NOT_FOUND,"NOT_FOUND","资源不存在"); }
    static ApiException conflict() { return new ApiException(HttpStatus.CONFLICT,"REVISION_CONFLICT","资源已修改，请刷新后重试"); }
    static ApiException invalid(String message) { return new ApiException(HttpStatus.BAD_REQUEST,"VALIDATION_ERROR",message); }
    static String id() { return UUID.randomUUID().toString(); }
    static String safeId(String value) { try { if(!UUID.fromString(value).toString().equals(value))throw missing();return value; }catch(IllegalArgumentException e){throw missing();} }
    private static String cleanName(String value) {
        String cleaned=value.trim();if(cleaned.isBlank()||cleaned.chars().anyMatch(c->c<32||c==127))throw invalid("名称无效");return cleaned;
    }
    private static String text(String value) { return value==null?"":value; }
    private static void page(int limit,int offset) { if(limit<1||limit>200||offset<0)throw invalid("分页参数无效"); }
    private static <T> QueryWrapper<T> paged(QueryWrapper<T> q,int limit,int offset) {
        page(limit,offset);return q.orderByDesc("created_at").orderByDesc("id").last("LIMIT "+limit+" OFFSET "+offset);
    }
    String encode(Object value) { try{return json.writeValueAsString(value);}catch(JsonProcessingException e){throw new IllegalStateException(e);} }
    JsonNode decode(String value) { try{return json.readTree(value);}catch(JsonProcessingException e){throw new IllegalStateException(e);} }
    public Project project(UserPrincipal u,String pid) {
        Project p=projects.selectOne(new QueryWrapper<Project>().eq("id",safeId(pid)).eq("owner_user_id",u.id()).eq("deleted",false));
        if(p==null)throw missing();return p;
    }
    private void lockProject(UserPrincipal u,String pid) { if(resources.lockProject(safeId(pid),u.id())==null)throw missing(); }
    public Page<Project> projects(UserPrincipal u,int limit,int offset) {
        page(limit,offset);long count=projects.selectCount(new QueryWrapper<Project>().eq("owner_user_id",u.id()).eq("deleted",false));
        return new Page<>(projects.selectList(paged(new QueryWrapper<Project>().eq("owner_user_id",u.id()).eq("deleted",false),limit,offset)),count,limit,offset);
    }
    public Project createProject(UserPrincipal u,ProjectWrite body) {
        Project p=new Project();p.id=id();p.ownerUserId=u.id();p.name=cleanName(body.name());p.description=text(body.description());p.revision=1;
        projects.insert(p);return project(u,p.id);
    }
    @Transactional public Project updateProject(UserPrincipal u,String pid,ProjectWrite body) {
        project(u,pid);if(body.revision()==null)throw invalid("缺少修订编号");
        int updated=projects.update(new UpdateWrapper<Project>().eq("id",pid).eq("owner_user_id",u.id()).eq("deleted",false).eq("revision",body.revision())
                .set("name",cleanName(body.name())).set("description",text(body.description())).setSql("revision=revision+1"));
        if(updated!=1)throw conflict();return project(u,pid);
    }
    @Transactional public void deleteProject(UserPrincipal u,String pid) {
        lockProject(u,pid);
        for(Execution e:executions.selectList(new QueryWrapper<Execution>().eq("project_id",pid))) {
            if(Set.of("completed","partial","failed","cancelled","interrupted","SUBMISSION_REJECTED").contains(e.status))continue;
            JsonNode state=executor.json(HttpMethod.GET,"/internal/v1/projects/"+pid+"/executions/"+e.id,null);
            if(!Set.of("completed","partial","failed","cancelled","interrupted").contains(state.path("batch").path("status").asText()))
                throw new ApiException(HttpStatus.CONFLICT,"PROJECT_BUSY","项目存在未完成执行，不能删除");
        }
        projects.update(new UpdateWrapper<Project>().eq("id",pid).set("deleted",true).setSql("revision=revision+1"));
    }
    public Page<Asset> assets(UserPrincipal u,String pid,int limit,int offset) {
        project(u,pid);page(limit,offset);
        return new Page<>(assets.selectList(paged(new QueryWrapper<Asset>().eq("project_id",pid).eq("deleted",false),limit,offset)),
                assets.selectCount(new QueryWrapper<Asset>().eq("project_id",pid).eq("deleted",false)),limit,offset);
    }
    public Asset asset(UserPrincipal u,String pid,String aid) {
        project(u,pid);Asset a=assets.selectOne(new QueryWrapper<Asset>().eq("id",safeId(aid)).eq("project_id",pid).eq("deleted",false));
        if(a==null)throw missing();return a;
    }
    Path path(Asset a) {
        Path p=files.resolve(safeId(a.storageKey)).normalize();
        if(!p.getParent().equals(files))throw missing();return p;
    }
    @Transactional public Asset upload(UserPrincipal u,String pid,MultipartFile file,String language) {
        lockProject(u,pid);
        if(file.isEmpty()||file.getSize()>268435456L)throw invalid("文件为空或超过256MiB");
        if(language==null||language.isBlank()||language.length()>32)throw invalid("源语言无效");
        String filename=text(file.getOriginalFilename()).replace('\\','/');filename=filename.substring(filename.lastIndexOf('/')+1);
        if(filename.isBlank()||filename.length()>255||filename.chars().anyMatch(c->c<32))throw invalid("文件名无效");
        JsonNode policy=executor.json(HttpMethod.GET,"/api/v1/upload-policy",null);
        String extension=filename.contains(".")?filename.substring(filename.lastIndexOf('.')+1).toLowerCase(Locale.ROOT):"";
        boolean supported=false;for(JsonNode allowed:policy.path("allowed_extensions"))if(allowed.asText().equalsIgnoreCase(extension))supported=true;
        if(!supported)throw invalid("不支持此音频格式");
        if(file.getSize()>Math.min(268435456L,policy.path("max_upload_bytes").asLong(268435456L)))throw invalid("文件超过执行服务上传限制");
        Asset a=new Asset();a.id=id();a.projectId=pid;a.filename=filename;a.sourceLanguage=language;
        a.size=file.getSize();a.storageKey=id();a.mediaType="application/octet-stream";
        try {
            Files.createDirectories(files);
            MessageDigest digest=MessageDigest.getInstance("SHA-256");
            try(InputStream input=new DigestInputStream(file.getInputStream(),digest)) {Files.copy(input,path(a));}
            a.sha256=HexFormat.of().formatHex(digest.digest());
            assets.insert(a);
        }catch(IOException|NoSuchAlgorithmException e){throw new ApiException(HttpStatus.INTERNAL_SERVER_ERROR,"STORAGE_ERROR","素材存储失败");}
        return asset(u,pid,a.id);
    }
    @Transactional public void deleteAsset(UserPrincipal u,String pid,String aid) {
        lockProject(u,pid);asset(u,pid,aid);
        if(resources.assetReferences(aid)>0)throw new ApiException(HttpStatus.CONFLICT,"ASSET_IN_USE","素材已被音频组引用");
        assets.update(new UpdateWrapper<Asset>().eq("id",aid).eq("project_id",pid).set("deleted",true));
    }
    public AudioGroup group(UserPrincipal u,String pid,String gid) {
        project(u,pid);AudioGroup g=groups.selectOne(new QueryWrapper<AudioGroup>().eq("id",safeId(gid)).eq("project_id",pid));
        if(g==null)throw missing();return g;
    }
    GroupView view(AudioGroup g) { return new GroupView(g.id,g.projectId,g.name,g.background,g.mode,g.revision,resources.groupAssets(g.id),g.createdAt,g.updatedAt); }
    public GroupView groupView(UserPrincipal u,String pid,String gid) {return view(group(u,pid,gid));}
    public Page<GroupView> groups(UserPrincipal u,String pid,int limit,int offset) {
        project(u,pid);page(limit,offset);
        return new Page<>(groups.selectList(paged(new QueryWrapper<AudioGroup>().eq("project_id",pid),limit,offset)).stream().map(this::view).toList(),
                groups.selectCount(new QueryWrapper<AudioGroup>().eq("project_id",pid)),limit,offset);
    }
    @Transactional public GroupView saveGroup(UserPrincipal u,String pid,String gid,GroupWrite body) {
        lockProject(u,pid);
        if(text(body.background()).getBytes(java.nio.charset.StandardCharsets.UTF_8).length>65536)throw invalid("背景超过64KiB");
        if(new HashSet<>(body.assetIds()).size()!=body.assetIds().size())throw invalid("音频组不允许重复素材");
        for(String aid:body.assetIds())asset(u,pid,aid);
        if(gid==null) {
            AudioGroup g=new AudioGroup();g.id=id();g.projectId=pid;g.name=cleanName(body.name());g.background=text(body.background());g.mode=body.mode();g.revision=1;
            groups.insert(g);gid=g.id;
        }else {
            group(u,pid,gid);if(body.revision()==null)throw invalid("缺少修订编号");
            int count=groups.update(new UpdateWrapper<AudioGroup>().eq("id",gid).eq("project_id",pid).eq("revision",body.revision())
                .set("name",cleanName(body.name())).set("background",text(body.background())).set("mode",body.mode()).setSql("revision=revision+1"));
            if(count!=1)throw conflict();resources.clearGroup(gid);
        }
        int position=0;for(String aid:body.assetIds())resources.addGroupAsset(gid,position++,aid);
        return groupView(u,pid,gid);
    }
    @Transactional public void deleteGroup(UserPrincipal u,String pid,String gid) {
        lockProject(u,pid);group(u,pid,gid);resources.clearGroup(gid);groups.deleteById(gid);
    }
    public Workflow workflow(UserPrincipal u,String wid) {
        Workflow w=workflows.selectById(safeId(wid));
        if(w==null||(!"ADMIN".equals(u.role())&&(!w.enabled||resources.lastVersion(wid)==0)))throw missing();return w;
    }
    public Page<Map<String,Object>> workflows(UserPrincipal u,int limit,int offset) {
        page(limit,offset);QueryWrapper<Workflow> filter=new QueryWrapper<>();
        if(!"ADMIN".equals(u.role()))filter.eq("enabled",true).inSql("id","SELECT workflow_id FROM vt_workflow_version");
        long total=workflows.selectCount(filter);
        var items=workflows.selectList(paged(filter,limit,offset)).stream().map(w->{
            Map<String,Object> m=new LinkedHashMap<>();m.put("id",w.id);m.put("name",w.name);m.put("description",w.description);
            m.put("revision",w.revision);m.put("enabled",w.enabled);m.put("latestVersion",resources.lastVersion(w.id));m.put("createdAt",w.createdAt);m.put("updatedAt",w.updatedAt);return m;
        }).toList();return new Page<>(items,total,limit,offset);
    }
    public Workflow createWorkflow(UserPrincipal u,WorkflowWrite body) {
        admin(u);Workflow w=new Workflow();w.id=id();w.name=cleanName(body.name());w.description=text(body.description());
        w.revision=1;w.enabled=true;w.createdBy=u.id();w.updatedBy=u.id();
        JsonNode capabilities=executor.json(HttpMethod.GET,"/api/v1/capabilities",null);
        JsonNode defaultGraph=capabilities.path("workflow").path("default_graph");
        if(!defaultGraph.isObject())throw new ApiException(HttpStatus.BAD_GATEWAY,"CAPABILITIES_INVALID","执行目录缺少默认工作流");
        ObjectNode graph=defaultGraph.deepCopy();graph.put("expected_revision",0);graph.put("schema_version","4.0");
        JsonNode saved=executor.json(HttpMethod.PUT,"/internal/v1/templates/"+w.id+"/workflow",graph);
        w.graphJson=encode(saved);workflows.insert(w);return workflow(u,w.id);
    }
    @Transactional public Workflow updateWorkflow(UserPrincipal u,String wid,WorkflowWrite body) {
        admin(u);workflow(u,wid);if(body.revision()==null)throw invalid("缺少修订编号");
        int count=workflows.update(new UpdateWrapper<Workflow>().eq("id",wid).eq("revision",body.revision())
            .set("name",cleanName(body.name())).set("description",text(body.description())).set("updated_by",u.id()).setSql("revision=revision+1"));
        if(count!=1)throw conflict();return workflow(u,wid);
    }
    public void deleteWorkflow(UserPrincipal u,String wid) {admin(u);workflow(u,wid);workflows.update(new UpdateWrapper<Workflow>().eq("id",wid).set("enabled",false).set("updated_by",u.id()));}
    public JsonNode graph(UserPrincipal u,String wid) {
        Workflow w=workflow(u,wid);if("ADMIN".equals(u.role()))return decode(w.graphJson);
        return version(u,wid,resources.lastVersion(wid)).graph();
    }
    @Transactional public JsonNode saveGraph(UserPrincipal u,String wid,JsonNode body) {
        admin(u);resources.lockWorkflow(safeId(wid));Workflow w=workflow(u,wid);
        if(!body.isObject()||!body.path("schema_version").asText().equals("4.0")||!body.path("expected_revision").canConvertToInt())throw invalid("工作流文档无效");
        if(body.path("expected_revision").intValue()!=decode(w.graphJson).path("revision").asInt())throw conflict();
        JsonNode saved=executor.json(HttpMethod.PUT,"/internal/v1/templates/"+wid+"/workflow",body);
        workflows.update(new UpdateWrapper<Workflow>().eq("id",wid).eq("revision",w.revision)
            .set("graph_json",encode(saved)).set("revision",w.revision+1).set("updated_by",u.id()));return saved;
    }
    public JsonNode validate(UserPrincipal u,String wid,JsonNode body) {admin(u);workflow(u,wid);return executor.json(HttpMethod.POST,"/internal/v1/templates/"+wid+"/validate",body);}
    public Version version(UserPrincipal u,String wid,int version) {
        workflow(u,wid);Map<String,Object> row=resources.version(wid,version);if(row==null)throw missing();return versionRow(row);
    }
    private Version versionRow(Map<String,Object> row) {
        return new Version((String)row.get("workflow_id"),((Number)row.get("version")).intValue(),
            decode((String)row.get("graph_json")),decode((String)row.get("bindings_json")),row.get("created_at"));
    }
    public Page<Version> versions(UserPrincipal u,String wid,int limit,int offset) {
        workflow(u,wid);page(limit,offset);return new Page<>(resources.versions(wid,limit,offset).stream().map(this::versionRow).toList(),resources.versionCount(wid),limit,offset);
    }
    @Transactional public Version publish(UserPrincipal u,String wid,int revision) {
        admin(u);resources.lockWorkflow(safeId(wid));Workflow w=workflow(u,wid);if(w.revision!=revision)throw conflict();
        Integer already=resources.revisionVersion(wid,revision);if(already!=null)return version(u,wid,already);
        int next=resources.lastVersion(wid)+1;
        JsonNode frozen=decode(w.graphJson);
        ObjectNode validate=json.createObjectNode();validate.put("schema_version","4.0");validate.set("nodes",frozen.path("nodes"));validate.set("edges",frozen.path("edges"));
        JsonNode validation=executor.json(HttpMethod.POST,"/internal/v1/templates/"+wid+"/validate",validate);
        if(!validation.path("valid").asBoolean())throw invalid("工作流校验未通过");
        JsonNode bindings=bindingDescriptors(frozen);
        resources.publish(wid,next,revision,encode(frozen),encode(bindings),u.id());return version(u,wid,next);
    }
    JsonNode bindingDescriptors(JsonNode graph) {
        ObjectNode request=json.createObjectNode();request.put("schema_version","4.0");
        request.set("nodes",graph.path("nodes"));request.set("edges",graph.path("edges"));
        return executor.json(HttpMethod.POST,"/internal/v1/resource-bindings",request).path("bindings");
    }
    public JsonNode capabilities() {return executor.json(HttpMethod.GET,"/api/v1/capabilities",null);}
}
