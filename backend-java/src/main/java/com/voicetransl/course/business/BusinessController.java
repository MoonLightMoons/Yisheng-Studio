package com.voicetransl.course.business;

import static com.voicetransl.course.business.BusinessDtos.*;
import com.fasterxml.jackson.databind.JsonNode;
import com.voicetransl.course.common.ApiResponse;
import com.voicetransl.course.security.UserPrincipal;
import jakarta.validation.Valid;
import java.nio.charset.StandardCharsets;
import org.springframework.core.io.FileSystemResource;
import org.springframework.http.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;

@RestController
@RequestMapping("/api/v1")
public class BusinessController {
    private final BusinessService service;private final ExecutionService runs;private final ExecutorClient executor;
    public BusinessController(BusinessService service,ExecutionService runs,ExecutorClient executor){this.service=service;this.runs=runs;this.executor=executor;}
    @GetMapping("/projects") public ApiResponse<?> projects(@AuthenticationPrincipal UserPrincipal u,@RequestParam(defaultValue="50") int limit,@RequestParam(defaultValue="0") int offset){return ApiResponse.success(service.projects(u,limit,offset));}
    @PostMapping("/projects") @ResponseStatus(HttpStatus.CREATED) public ApiResponse<?> createProject(@AuthenticationPrincipal UserPrincipal u,@Valid @RequestBody ProjectWrite body){return ApiResponse.success(service.createProject(u,body));}
    @GetMapping("/projects/{pid}") public ApiResponse<?> project(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid){return ApiResponse.success(service.project(u,pid));}
    @PutMapping("/projects/{pid}") public ApiResponse<?> project(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid,@Valid @RequestBody ProjectWrite body){return ApiResponse.success(service.updateProject(u,pid,body));}
    @DeleteMapping("/projects/{pid}") public ApiResponse<?> deleteProject(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid){service.deleteProject(u,pid);return ApiResponse.success(null);}
    @GetMapping("/projects/{pid}/assets") public ApiResponse<?> assets(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid,@RequestParam(defaultValue="50") int limit,@RequestParam(defaultValue="0") int offset){return ApiResponse.success(service.assets(u,pid,limit,offset));}
    @PostMapping(value="/projects/{pid}/assets",consumes=MediaType.MULTIPART_FORM_DATA_VALUE) @ResponseStatus(HttpStatus.CREATED)
    public ApiResponse<?> upload(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid,@RequestPart MultipartFile file,@RequestParam String sourceLanguage){return ApiResponse.success(service.upload(u,pid,file,sourceLanguage));}
    @DeleteMapping("/projects/{pid}/assets/{aid}") public ApiResponse<?> deleteAsset(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid,@PathVariable String aid){service.deleteAsset(u,pid,aid);return ApiResponse.success(null);}
    @GetMapping("/projects/{pid}/assets/{aid}/source") public ResponseEntity<FileSystemResource> source(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid,@PathVariable String aid){
        Asset a=service.asset(u,pid,aid);return ResponseEntity.ok().contentType(MediaType.APPLICATION_OCTET_STREAM)
            .header(HttpHeaders.CONTENT_DISPOSITION,ContentDisposition.attachment().filename(a.filename,StandardCharsets.UTF_8).build().toString())
            .header("X-Content-Type-Options","nosniff").header(HttpHeaders.CACHE_CONTROL,"no-store").contentLength(a.size).body(new FileSystemResource(service.path(a)));
    }
    @GetMapping("/projects/{pid}/audio-groups") public ApiResponse<?> groups(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid,@RequestParam(defaultValue="50") int limit,@RequestParam(defaultValue="0") int offset){return ApiResponse.success(service.groups(u,pid,limit,offset));}
    @PostMapping("/projects/{pid}/audio-groups") @ResponseStatus(HttpStatus.CREATED) public ApiResponse<?> createGroup(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid,@Valid @RequestBody GroupWrite body){return ApiResponse.success(service.saveGroup(u,pid,null,body));}
    @GetMapping("/projects/{pid}/audio-groups/{gid}") public ApiResponse<?> group(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid,@PathVariable String gid){return ApiResponse.success(service.groupView(u,pid,gid));}
    @PutMapping("/projects/{pid}/audio-groups/{gid}") public ApiResponse<?> updateGroup(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid,@PathVariable String gid,@Valid @RequestBody GroupWrite body){return ApiResponse.success(service.saveGroup(u,pid,gid,body));}
    @DeleteMapping("/projects/{pid}/audio-groups/{gid}") public ApiResponse<?> deleteGroup(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid,@PathVariable String gid){service.deleteGroup(u,pid,gid);return ApiResponse.success(null);}
    @GetMapping("/workflows") public ApiResponse<?> workflows(@AuthenticationPrincipal UserPrincipal u,@RequestParam(defaultValue="50") int limit,@RequestParam(defaultValue="0") int offset){return ApiResponse.success(service.workflows(u,limit,offset));}
    @PostMapping("/workflows") @ResponseStatus(HttpStatus.CREATED) public ApiResponse<?> createWorkflow(@AuthenticationPrincipal UserPrincipal u,@Valid @RequestBody WorkflowWrite body){return ApiResponse.success(service.createWorkflow(u,body));}
    @GetMapping("/workflows/{wid}") public ApiResponse<?> workflow(@AuthenticationPrincipal UserPrincipal u,@PathVariable String wid){return ApiResponse.success(service.workflow(u,wid));}
    @PutMapping("/workflows/{wid}") public ApiResponse<?> updateWorkflow(@AuthenticationPrincipal UserPrincipal u,@PathVariable String wid,@Valid @RequestBody WorkflowWrite body){return ApiResponse.success(service.updateWorkflow(u,wid,body));}
    @DeleteMapping("/workflows/{wid}") public ApiResponse<?> deleteWorkflow(@AuthenticationPrincipal UserPrincipal u,@PathVariable String wid){service.deleteWorkflow(u,wid);return ApiResponse.success(null);}
    @GetMapping("/workflows/{wid}/graph") public ApiResponse<?> graph(@AuthenticationPrincipal UserPrincipal u,@PathVariable String wid){return ApiResponse.success(service.graph(u,wid));}
    @PutMapping("/workflows/{wid}/graph") public ApiResponse<?> saveGraph(@AuthenticationPrincipal UserPrincipal u,@PathVariable String wid,@RequestBody JsonNode graph){return ApiResponse.success(service.saveGraph(u,wid,graph));}
    @PostMapping("/workflows/{wid}/validate") public ApiResponse<?> validate(@AuthenticationPrincipal UserPrincipal u,@PathVariable String wid,@RequestBody JsonNode graph){return ApiResponse.success(service.validate(u,wid,graph));}
    @PostMapping("/workflows/{wid}/publish") public ApiResponse<?> publish(@AuthenticationPrincipal UserPrincipal u,@PathVariable String wid,@Valid @RequestBody Publish body){return ApiResponse.success(service.publish(u,wid,body.revision()));}
    @GetMapping("/workflows/{wid}/versions") public ApiResponse<?> versions(@AuthenticationPrincipal UserPrincipal u,@PathVariable String wid,@RequestParam(defaultValue="50") int limit,@RequestParam(defaultValue="0") int offset){return ApiResponse.success(service.versions(u,wid,limit,offset));}
    @GetMapping("/workflows/{wid}/versions/{version}") public ApiResponse<?> version(@AuthenticationPrincipal UserPrincipal u,@PathVariable String wid,@PathVariable int version){return ApiResponse.success(service.version(u,wid,version));}
    @GetMapping("/capabilities") public ApiResponse<?> capabilities(){return ApiResponse.success(service.capabilities());}
    @GetMapping("/upload-policy") public ApiResponse<?> uploadPolicy(){return ApiResponse.success(executor.json(HttpMethod.GET,"/api/v1/upload-policy",null));}
    @GetMapping("/projects/{pid}/audio-groups/{gid}/result-candidates") public ApiResponse<?> candidates(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid,@PathVariable String gid,@RequestParam(defaultValue="100") int limit,@RequestParam(defaultValue="0") int offset){return ApiResponse.success(runs.resultCandidates(u,pid,gid,limit,offset));}
    @GetMapping("/projects/{pid}/audio-groups/{gid}/knowledge/branches") public ApiResponse<?> branches(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid,@PathVariable String gid,@RequestParam(defaultValue="50") int limit,@RequestParam(defaultValue="0") int offset){return ApiResponse.success(runs.branches(u,pid,gid,limit,offset));}
    @GetMapping("/projects/{pid}/audio-groups/{gid}/knowledge/branches/{bid}/versions") public ApiResponse<?> knowledgeVersions(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid,@PathVariable String gid,@PathVariable String bid,@RequestParam(defaultValue="50") int limit,@RequestParam(defaultValue="0") int offset){return ApiResponse.success(runs.knowledgeVersions(u,pid,gid,bid,limit,offset));}
    @PostMapping("/projects/{pid}/executions") @ResponseStatus(HttpStatus.ACCEPTED) public ApiResponse<?> submit(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid,@Valid @RequestBody Run body){return ApiResponse.success(runs.submit(u,pid,body));}
    @GetMapping("/projects/{pid}/executions") public ApiResponse<?> executions(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid,@RequestParam(defaultValue="50") int limit,@RequestParam(defaultValue="0") int offset){return ApiResponse.success(runs.list(u,pid,limit,offset));}
    @GetMapping("/projects/{pid}/executions/{eid}") public ApiResponse<?> execution(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid,@PathVariable String eid){return ApiResponse.success(runs.get(u,pid,eid));}
    @PostMapping("/projects/{pid}/executions/{eid}/cancel") public ApiResponse<?> cancel(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid,@PathVariable String eid){return ApiResponse.success(runs.cancel(u,pid,eid));}
    @GetMapping("/projects/{pid}/executions/{eid}/items") public ApiResponse<?> items(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid,@PathVariable String eid,@RequestParam(defaultValue="100") int limit,@RequestParam(defaultValue="0") int offset){return ApiResponse.success(runs.items(u,pid,eid,limit,offset));}
    @GetMapping("/projects/{pid}/executions/{eid}/audios/{aid}/runs/{rid}") public ApiResponse<?> run(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid,@PathVariable String eid,@PathVariable String aid,@PathVariable String rid){return ApiResponse.success(runs.run(u,pid,eid,aid,rid));}
    @GetMapping("/projects/{pid}/executions/{eid}/audios/{aid}/runs/{rid}/logs") public ApiResponse<?> logs(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid,@PathVariable String eid,@PathVariable String aid,@PathVariable String rid,@RequestParam(defaultValue="100") int limit,@RequestParam(name="after_seq",required=false) Long afterSeq){return ApiResponse.success(runs.logs(u,pid,eid,aid,rid,limit,afterSeq));}
    @GetMapping("/projects/{pid}/executions/{eid}/audios/{aid}/runs/{rid}/outputs/{nodeId}") public ResponseEntity<StreamingResponseBody> output(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid,@PathVariable String eid,@PathVariable String aid,@PathVariable String rid,@PathVariable String nodeId){return executor.download(runs.outputPath(u,pid,eid,aid,rid,nodeId));}
    @GetMapping("/projects/{pid}/executions/{eid}/download") public ResponseEntity<StreamingResponseBody> download(@AuthenticationPrincipal UserPrincipal u,@PathVariable String pid,@PathVariable String eid){return executor.download(runs.zipPath(u,pid,eid));}
}
