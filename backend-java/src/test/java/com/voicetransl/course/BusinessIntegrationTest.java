package com.voicetransl.course;

import static org.assertj.core.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

import com.fasterxml.jackson.databind.*;
import com.voicetransl.course.auth.*;
import com.voicetransl.course.business.*;
import com.voicetransl.course.common.ApiException;
import com.voicetransl.course.security.*;
import com.voicetransl.course.user.*;
import java.util.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.*;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.*;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.test.context.*;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.*;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;

@SpringBootTest
@AutoConfigureMockMvc(print=MockMvcPrint.NONE)
@Transactional
class BusinessIntegrationTest {
    @Autowired MockMvc mvc;@Autowired ObjectMapper json;@Autowired AuthService auth;@Autowired UserMapper users;
    @Autowired JwtService jwt;@Autowired WorkflowService workflows;@Autowired ExecutionMapper executions;
    @MockitoBean ExecutorClient executor;
    @DynamicPropertySource static void database(DynamicPropertyRegistry registry)throws Exception {AuthIntegrationTest.isolatedDatabase(registry);}
    @BeforeEach void uploadPolicy()throws Exception {
        when(executor.json(eq(HttpMethod.GET),eq("/api/v1/upload-policy"),isNull())).thenReturn(json.readTree("{\"allowed_extensions\":[\"wav\",\"flac\"],\"max_upload_bytes\":268435456,\"upload_concurrency\":3}"));
    }
    record Account(UserPrincipal principal,String token) {}
    Account account(boolean admin) {
        String username="biz_"+UUID.randomUUID().toString().replace("-","").substring(0,20);
        var response=auth.register(new RegisterRequest(username,"Synthetic-test-password-42",null));
        UserEntity user=users.selectById(response.id());
        if(admin){user.setRole("ADMIN");users.updateById(user);}
        return new Account(new UserPrincipal(user.getId(),user.getUsername(),user.getRole()),jwt.issue(user.getId()));
    }
    JsonNode data(MvcResult result)throws Exception{return json.readTree(result.getResponse().getContentAsByteArray()).path("data");}
    String project(Account account)throws Exception {
        return data(mvc.perform(post("/api/v1/projects").header("Authorization","Bearer "+account.token())
            .contentType(MediaType.APPLICATION_JSON).content("{\"name\":\"Synthetic project\"}"))
            .andExpect(status().isCreated()).andReturn()).path("id").asText();
    }
    @Test void projectFiltersCountOnlyVisibleLiteralMatchesAndKeepStablePages() throws Exception {
        Account owner = account(false);
        Account other = account(false);
        for (var candidate : List.of(owner, owner, other)) {
            mvc.perform(post("/api/v1/projects")
                    .header("Authorization", "Bearer " + candidate.token())
                    .contentType(MediaType.APPLICATION_JSON)
                    .content("{\"name\":\"Project 100%_\"}"))
                    .andExpect(status().isCreated());
        }
        project(owner);
        String first = data(mvc.perform(get("/api/v1/projects")
                .param("name", "%_").param("createdFrom", "2020-01-01")
                .param("createdTo", "2099-12-31").param("limit", "1")
                .header("Authorization", "Bearer " + owner.token()))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.total").value(2))
                .andExpect(jsonPath("$.data.items.length()").value(1))
                .andReturn()).path("items").get(0).path("id").asText();
        String second = data(mvc.perform(get("/api/v1/projects")
                .param("name", "%_").param("createdFrom", "2020-01-01")
                .param("createdTo", "2099-12-31").param("limit", "1").param("offset", "1")
                .header("Authorization", "Bearer " + owner.token()))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.total").value(2))
                .andExpect(jsonPath("$.data.items.length()").value(1))
                .andReturn()).path("items").get(0).path("id").asText();
        assertThat(second).isNotEqualTo(first);
        mvc.perform(get("/api/v1/projects").param("name", "%_").param("offset", "2")
                .header("Authorization", "Bearer " + owner.token()))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.total").value(2))
                .andExpect(jsonPath("$.data.items.length()").value(0));
        mvc.perform(get("/api/v1/projects").param("createdFrom", "2026-05-02")
                .param("createdTo", "2026-05-01").header("Authorization", "Bearer " + owner.token()))
                .andExpect(status().isBadRequest());
    }

    @Test void ownershipRevisionGroupReferencesAndSoftDeletionAreEnforced()throws Exception {
        Account owner=account(false),other=account(false),administrator=account(true);String pid=project(owner);
        for(Account stranger:List.of(other,administrator)) {
            mvc.perform(get("/api/v1/projects/"+pid).header("Authorization","Bearer "+stranger.token())).andExpect(status().isNotFound());
            mvc.perform(delete("/api/v1/projects/"+pid).header("Authorization","Bearer "+stranger.token())).andExpect(status().isNotFound());
        }
        mvc.perform(put("/api/v1/projects/"+pid).header("Authorization","Bearer "+owner.token()).contentType(MediaType.APPLICATION_JSON)
            .content("{\"name\":\"Renamed\",\"revision\":1}")).andExpect(status().isOk());
        mvc.perform(put("/api/v1/projects/"+pid).header("Authorization","Bearer "+owner.token()).contentType(MediaType.APPLICATION_JSON)
            .content("{\"name\":\"Stale\",\"revision\":1}")).andExpect(status().isConflict());
        MockMultipartFile file=new MockMultipartFile("file","synthetic.WAV","audio/wav",new byte[]{'R','I','F','F',0,0});
        String aid=data(mvc.perform(multipart("/api/v1/projects/"+pid+"/assets").file(file).param("sourceLanguage","zh")
            .header("Authorization","Bearer "+owner.token())).andExpect(status().isCreated()).andReturn()).path("id").asText();
        mvc.perform(multipart("/api/v1/projects/"+pid+"/assets").file(new MockMultipartFile("file","unsupported.txt","text/plain",new byte[]{1})).param("sourceLanguage","zh")
            .header("Authorization","Bearer "+owner.token())).andExpect(status().isBadRequest());
        String assetsPath = "/api/v1/projects/" + pid + "/assets";
        mvc.perform(get(assetsPath).param("filename", "thetic").param("sourceLanguage", "zh")
                .param("format", ".WAV").header("Authorization", "Bearer " + owner.token()))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.total").value(1))
                .andExpect(jsonPath("$.data.items[0].id").value(aid));
        mvc.perform(get(assetsPath).param("filename", "thetic").param("sourceLanguage", "zh")
                .param("format", "flac").header("Authorization", "Bearer " + owner.token()))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.total").value(0));
        mvc.perform(get(assetsPath).param("format", "wav").header("Authorization", "Bearer " + other.token()))
                .andExpect(status().isNotFound());
        String gid=data(mvc.perform(post("/api/v1/projects/"+pid+"/audio-groups").header("Authorization","Bearer "+owner.token())
            .contentType(MediaType.APPLICATION_JSON).content(json.writeValueAsBytes(Map.of("name","Group","mode","shared","assetIds",List.of(aid)))))
            .andExpect(status().isCreated()).andReturn()).path("id").asText();
        mvc.perform(delete("/api/v1/projects/"+pid+"/assets/"+aid).header("Authorization","Bearer "+owner.token())).andExpect(status().isConflict());
        mvc.perform(get("/api/v1/projects/"+pid+"/assets/"+aid+"/source").header("Authorization","Bearer "+other.token())).andExpect(status().isNotFound());
        mvc.perform(delete("/api/v1/projects/"+pid+"/audio-groups/"+gid).header("Authorization","Bearer "+owner.token())).andExpect(status().isOk());
        mvc.perform(delete("/api/v1/projects/"+pid+"/assets/"+aid).header("Authorization","Bearer "+owner.token())).andExpect(status().isOk());
        mvc.perform(get("/api/v1/projects/"+pid+"/assets/"+aid+"/source").header("Authorization","Bearer "+owner.token())).andExpect(status().isNotFound());
        mvc.perform(delete("/api/v1/projects/"+pid).header("Authorization","Bearer "+owner.token())).andExpect(status().isOk());
        mvc.perform(get("/api/v1/projects/"+pid).header("Authorization","Bearer "+owner.token())).andExpect(status().isNotFound());
    }
    @Test void userCannotWriteAnyWorkflowEndpointOrInjectGraphAtSubmission()throws Exception {
        Account user=account(false);String unknown=UUID.randomUUID().toString();String prefix="/api/v1/workflows/"+unknown;
        mvc.perform(post("/api/v1/workflows").header("Authorization","Bearer "+user.token()).contentType(MediaType.APPLICATION_JSON).content("{\"name\":\"Forbidden\"}")).andExpect(status().isForbidden());
        mvc.perform(put(prefix).header("Authorization","Bearer "+user.token()).contentType(MediaType.APPLICATION_JSON).content("{\"name\":\"Forbidden\",\"revision\":1}")).andExpect(status().isForbidden());
        mvc.perform(put(prefix+"/graph").header("Authorization","Bearer "+user.token()).contentType(MediaType.APPLICATION_JSON).content("{}")).andExpect(status().isForbidden());
        mvc.perform(post(prefix+"/validate").header("Authorization","Bearer "+user.token()).contentType(MediaType.APPLICATION_JSON).content("{}")).andExpect(status().isForbidden());
        mvc.perform(post(prefix+"/publish").header("Authorization","Bearer "+user.token()).contentType(MediaType.APPLICATION_JSON).content("{\"revision\":1}")).andExpect(status().isForbidden());
        mvc.perform(delete(prefix).header("Authorization","Bearer "+user.token())).andExpect(status().isForbidden());
        String pid=project(user);
        mvc.perform(post("/api/v1/projects/"+pid+"/executions").header("Authorization","Bearer "+user.token()).contentType(MediaType.APPLICATION_JSON)
            .content(json.writeValueAsBytes(Map.of("workflowId",unknown,"version",1,"bindings",Map.of(),"nodes",List.of())))).andExpect(status().isBadRequest());
        verify(executor,never()).json(eq(HttpMethod.PUT),anyString(),any());
    }
    @Test void publicationFreezesGraphAndExecutionReplayKeepsOneIntent()throws Exception {
        Account admin=account(true),user=account(false);String pid=project(user);
        JsonNode graph=json.readTree("{\"schema_version\":\"4.0\",\"revision\":1,\"workflow_revision\":1,\"nodes\":[],\"edges\":[]}");
        when(executor.json(eq(HttpMethod.GET),eq("/api/v1/capabilities"),isNull())).thenReturn(json.readTree("{\"workflow\":{\"default_graph\":{\"nodes\":[],\"edges\":[]}}}"));
        when(executor.json(eq(HttpMethod.PUT),contains("/templates/"),any())).thenReturn(graph);
        when(executor.json(eq(HttpMethod.POST),endsWith("/validate"),any())).thenReturn(json.readTree("{\"valid\":true,\"errors\":[]}"));
        when(executor.json(eq(HttpMethod.POST),eq("/internal/v1/resource-bindings"),any())).thenReturn(json.readTree("{\"bindings\":[]}"));
        Workflow workflow=workflows.createWorkflow(admin.principal(),new BusinessDtos.WorkflowWrite("Template",null,null));
        mvc.perform(get("/api/v1/workflows/"+workflow.id).header("Authorization","Bearer "+user.token())).andExpect(status().isNotFound());
        mvc.perform(get("/api/v1/workflows").param("published", "false").param("name", "Templ")
                .param("createdTo", "2099-12-31").header("Authorization", "Bearer " + admin.token()))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.total").value(1));
        mvc.perform(get("/api/v1/workflows").param("published", "false").param("name", "Templ")
                .header("Authorization", "Bearer " + user.token()))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.total").value(0));
        var version=workflows.publish(admin.principal(),workflow.id,1);assertThat(version.version()).isEqualTo(1);
        workflows.updateWorkflow(admin.principal(),workflow.id,new BusinessDtos.WorkflowWrite("Renamed",null,1));
        assertThat(workflows.version(user.principal(),workflow.id,1).graph()).isEqualTo(graph);
        mvc.perform(get("/api/v1/workflows").param("published", "true").param("name", "named")
                .param("createdFrom", "2020-01-01").header("Authorization", "Bearer " + user.token()))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.total").value(1))
                .andExpect(jsonPath("$.data.items[0].id").value(workflow.id));
        String eid=UUID.randomUUID().toString();
        when(executor.json(eq(HttpMethod.GET),contains("/executions/"),isNull())).thenThrow(new ApiException(HttpStatus.NOT_FOUND,"NOT_FOUND","missing"));
        when(executor.json(eq(HttpMethod.POST),contains("/executions/"),any())).thenReturn(json.readTree("{\"batch_id\":\"batch_synthetic\",\"batch\":{\"status\":\"queued\"}}"));
        var run=new BusinessDtos.Run(workflow.id,1,Map.of(),eid);
        mvc.perform(post("/api/v1/projects/"+pid+"/executions").header("Authorization","Bearer "+user.token()).contentType(MediaType.APPLICATION_JSON).content(json.writeValueAsBytes(run)))
            .andExpect(status().isAccepted()).andExpect(jsonPath("$.data.id").value(eid));
        assertThat(executions.selectById(eid)).isNotNull();
        String runsPath = "/api/v1/projects/" + pid + "/executions";
        mvc.perform(get(runsPath).param("workflowName", "named").param("status", "queued")
                .param("createdFrom", "2020-01-01").header("Authorization", "Bearer " + user.token()))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.total").value(1))
                .andExpect(jsonPath("$.data.items[0].id").value(eid));
        mvc.perform(get(runsPath).param("workflowName", "Template").param("status", "queued")
                .header("Authorization", "Bearer " + user.token()))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.total").value(0));
        mvc.perform(get(runsPath).param("workflowName", "named").param("status", "failed")
                .header("Authorization", "Bearer " + user.token()))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.total").value(0));
        Execution uncertain=executions.selectById(eid);uncertain.status="SUBMISSION_UNKNOWN";executions.updateById(uncertain);
        when(executor.json(eq(HttpMethod.GET),contains("/executions/"),isNull())).thenReturn(json.readTree("{\"batch_id\":\"batch_synthetic\",\"batch\":{\"status\":\"completed\"}}"));
        mvc.perform(post("/api/v1/projects/"+pid+"/executions").header("Authorization","Bearer "+user.token()).contentType(MediaType.APPLICATION_JSON).content(json.writeValueAsBytes(run)))
            .andExpect(status().isAccepted()).andExpect(jsonPath("$.data.status").value("completed"));
        verify(executor,times(1)).json(eq(HttpMethod.PUT),eq("/internal/v1/projects/"+pid),any());
        verify(executor,times(1)).json(eq(HttpMethod.POST),eq("/internal/v1/projects/"+pid+"/executions/"+eid),any());
        String itemEndpoint="/api/v1/projects/"+pid+"/batches/batch_synthetic/items?limit=100&offset=0";
        when(executor.json(eq(HttpMethod.GET),eq(itemEndpoint),isNull())).thenReturn(json.readTree("{\"items\":[],\"total\":0,\"limit\":100,\"offset\":0}"));
        mvc.perform(get("/api/v1/projects/"+pid+"/executions/"+eid+"/items").header("Authorization","Bearer "+user.token()))
            .andExpect(status().isOk()).andExpect(jsonPath("$.data.limit").value(100));
        verify(executor).json(eq(HttpMethod.GET),eq(itemEndpoint),isNull());
        mvc.perform(get("/api/v1/projects/"+pid+"/executions/"+eid+"/items?limit=101").header("Authorization","Bearer "+user.token()))
            .andExpect(status().isBadRequest());
        verify(executor,never()).json(eq(HttpMethod.GET),contains("items?limit=101"),isNull());
        String audioId=UUID.randomUUID().toString(),runId="wfr_"+UUID.randomUUID().toString().replace("-","");
        when(executor.json(eq(HttpMethod.GET),eq(itemEndpoint),isNull())).thenReturn(json.readTree("{\"items\":[{\"audio_id\":\""+audioId+"\",\"run_id\":\""+runId+"\"}],\"total\":1,\"limit\":100,\"offset\":0}"));
        StreamingResponseBody stream=output->output.write("synthetic subtitle".getBytes(java.nio.charset.StandardCharsets.UTF_8));
        when(executor.download(anyString())).thenReturn(ResponseEntity.ok().contentType(MediaType.APPLICATION_OCTET_STREAM).body(stream));
        String download="/api/v1/projects/"+pid+"/executions/"+eid+"/audios/"+audioId+"/runs/"+runId+"/outputs/output";
        mvc.perform(get(download)).andExpect(status().isUnauthorized());
        MvcResult asynchronous=mvc.perform(get(download).header("Authorization","Bearer "+user.token()))
            .andExpect(request().asyncStarted()).andReturn();
        mvc.perform(asyncDispatch(asynchronous)).andExpect(status().isOk()).andExpect(content().string("synthetic subtitle"));
        mvc.perform(get("/api/v1/projects/"+pid).header("Authorization","Bearer "+user.token())).andExpect(status().isOk());
        String logRoute="/api/v1/projects/"+pid+"/executions/"+eid+"/audios/"+audioId+"/runs/"+runId+"/logs";
        String upstreamLogs="/api/v1/projects/"+pid+"/audios/"+audioId+"/workflow-runs/"+runId+"/logs";
        when(executor.json(eq(HttpMethod.GET),eq(upstreamLogs+"?limit=100"),isNull())).thenReturn(json.readTree("{\"records\":[],\"has_more\":false}"));
        when(executor.json(eq(HttpMethod.GET),eq(upstreamLogs+"?limit=500&after_seq=42"),isNull())).thenReturn(json.readTree("{\"records\":[{\"seq\":43}],\"has_more\":false}"));
        when(executor.json(eq(HttpMethod.GET),eq(upstreamLogs+"?limit=1&after_seq=0"),isNull())).thenReturn(json.readTree("{\"records\":[{\"seq\":1}],\"has_more\":true}"));
        mvc.perform(get(logRoute).header("Authorization","Bearer "+user.token())).andExpect(status().isOk());
        mvc.perform(get(logRoute+"?limit=500&after_seq=42").header("Authorization","Bearer "+user.token()))
            .andExpect(status().isOk()).andExpect(jsonPath("$.data.records[0].seq").value(43));
        mvc.perform(get(logRoute+"?limit=1&after_seq=0").header("Authorization","Bearer "+user.token())).andExpect(status().isOk());
        for(String query:List.of("limit=0","limit=501","limit=wrong","after_seq=-1","after_seq=wrong","after_seq=9223372036854775808"))
            mvc.perform(get(logRoute+"?"+query).header("Authorization","Bearer "+user.token())).andExpect(status().isBadRequest());
        verify(executor).json(eq(HttpMethod.GET),eq(upstreamLogs+"?limit=100"),isNull());
        verify(executor).json(eq(HttpMethod.GET),eq(upstreamLogs+"?limit=500&after_seq=42"),isNull());
        verify(executor).json(eq(HttpMethod.GET),eq(upstreamLogs+"?limit=1&after_seq=0"),isNull());
        mvc.perform(post("/api/v1/projects/"+pid+"/executions").header("Authorization","Bearer "+user.token()).contentType(MediaType.APPLICATION_JSON)
            .content(json.writeValueAsBytes(new BusinessDtos.Run(workflow.id,2,Map.of(),eid)))).andExpect(status().isConflict());
        Account stranger=account(false);
        mvc.perform(get(logRoute+"?limit=500&after_seq=42").header("Authorization","Bearer "+stranger.token())).andExpect(status().isNotFound());
        mvc.perform(get(download).header("Authorization","Bearer "+stranger.token())).andExpect(status().isNotFound());
        mvc.perform(get("/api/v1/projects/"+pid+"/executions/"+eid).header("Authorization","Bearer "+stranger.token())).andExpect(status().isNotFound());
    }
}
