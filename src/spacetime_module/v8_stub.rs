//! Stand-in for the V8 host, used for a local test build without the V8 binary.
//! JavaScript modules are refused. WebAssembly modules and all database code are unchanged.
#![allow(unused_variables, clippy::all)]
use super::module_host::{
    CallHttpHandlerParams, CallProcedureParams, CallReducerParams, IdcDeliveryFailure, IdcMessageParams,
    IdcReducerCallOutcome, InstanceManagerMetrics, ModuleInfo, ModuleWithInstance, UpdateEnvironmentResult,
};
use super::UpdateDatabaseResult;
use crate::client::ClientActorId;
use crate::config::V8Config;
use crate::host::host_controller::CallProcedureReturn;
use crate::host::module_host::{
    ClientConnectedError, FileDeleteOutcome, HttpHandlerCallError, OneOffQueryRequest, SqlCommand, SqlCommandResult,
    ViewCommand, ViewCommandMetric, ViewCommandResult,
};
use crate::host::scheduler::{CallScheduledFunctionResult, ScheduledFunctionParams};
use crate::host::wasm_common::module_host_actor::ReducerSuccessAction;
use crate::host::{InitDatabaseResult, ReducerCallError, ReducerCallResult, ReducerCallResultWithTxOffset, Scheduler};
use crate::module_host_context::ModuleCreationContext;
use crate::replica_context::ReplicaContext;
use crate::util::jobs::AllocatedJobCore;
use spacetimedb_auth::identity::ConnectionAuthCtx;
use spacetimedb_datastore::traits::Program;
use spacetimedb_lib::{ConnectionId, FileRef, Identity};
use spacetimedb_schema::auto_migrate::MigrationPolicy;
use std::collections::BTreeMap;
use std::num::NonZeroUsize;
use std::sync::Arc;

#[derive(Default)]
pub struct V8Runtime;
impl V8Runtime {
    pub fn new(config: V8Config) -> Self {
        Self
    }
    pub async fn make_actor(
        &self,
        mcc: ModuleCreationContext,
        program_bytes: &[u8],
        core: AllocatedJobCore,
    ) -> anyhow::Result<ModuleWithInstance> {
        anyhow::bail!("this test build has no JavaScript engine")
    }
}

#[derive(Copy, Clone)]
pub enum JsWorkerKind {
    Main,
    Procedure,
}
impl AsRef<str> for JsWorkerKind {
    fn as_ref(&self) -> &str {
        match self {
            Self::Main => "main",
            Self::Procedure => "procedure",
        }
    }
}

#[derive(Clone)]
pub enum JsModule {}
impl JsModule {
    pub fn replica_ctx(&self) -> &Arc<ReplicaContext> {
        match *self {}
    }
    pub fn scheduler(&self) -> &Scheduler {
        match *self {}
    }
    pub fn idc_sender(&self) -> super::idc_actor::IdcActorSender {
        match *self {}
    }
    pub fn info(&self) -> Arc<ModuleInfo> {
        match *self {}
    }
    pub(in crate::host) fn metrics(&self) -> InstanceManagerMetrics {
        match *self {}
    }
    pub(in crate::host) fn procedure_instance_pool_size(&self) -> NonZeroUsize {
        match *self {}
    }
    pub async fn create_instance(&self) -> JsProcedureInstance {
        match *self {}
    }
}

#[derive(Clone)]
pub enum JsMainInstance {}
impl JsMainInstance {
    pub async fn update_database(
        &self,
        program: Program,
        old_module_info: Arc<ModuleInfo>,
        policy: MigrationPolicy,
        environment: BTreeMap<String, String>,
    ) -> anyhow::Result<UpdateDatabaseResult> {
        match *self {}
    }
    pub async fn update_environment(
        &self,
        environment: BTreeMap<String, String>,
    ) -> anyhow::Result<UpdateEnvironmentResult> {
        match *self {}
    }
    pub async fn insert_uploaded_file(
        &self,
        row: spacetimedb_datastore::system_tables::StFileRow,
        upload: Option<spacetimedb_datastore::system_tables::StUploadRow>,
        uploader: Identity,
    ) -> anyhow::Result<crate::host::module_host::UploadedFileRecorded> {
        match *self {}
    }
    pub async fn call_reducer(&self, params: CallReducerParams) -> ReducerCallResult {
        match *self {}
    }
    pub async fn call_reducer_with_offset(&self, params: CallReducerParams) -> ReducerCallResultWithTxOffset {
        match *self {}
    }
    pub(in crate::host) async fn call_idc_reducer(
        &self,
        params: CallReducerParams,
        delivery: IdcMessageParams,
        on_success: ReducerSuccessAction,
    ) -> Result<IdcReducerCallOutcome, IdcDeliveryFailure> {
        match *self {}
    }
    pub(in crate::host) async fn call_scheduled_reducer(
        &self,
        params: ScheduledFunctionParams,
    ) -> CallScheduledFunctionResult {
        match *self {}
    }
    pub(in crate::host) async fn run_idc_callback_and_cleanup(
        &self,
        msg: crate::host::idc_actor::DeliveredMessage,
    ) -> anyhow::Result<()> {
        match *self {}
    }
    pub(in crate::host) async fn enqueue_reducer(&self, params: CallReducerParams, on_panic: JsFatalHook) {
        match *self {}
    }
    pub async fn clear_all_clients(&self) -> anyhow::Result<()> {
        match *self {}
    }
    pub async fn call_identity_connected(
        &self,
        caller_auth: ConnectionAuthCtx,
        caller_connection_id: ConnectionId,
    ) -> Result<(), ClientConnectedError> {
        match *self {}
    }
    pub async fn call_allow_file_delete(
        &self,
        caller_identity: Identity,
        caller_connection_id: ConnectionId,
        file_ref: FileRef,
    ) -> Result<FileDeleteOutcome, ReducerCallError> {
        match *self {}
    }
    pub async fn call_identity_disconnected(
        &self,
        caller_identity: Identity,
        caller_connection_id: ConnectionId,
    ) -> Result<(), ReducerCallError> {
        match *self {}
    }
    pub async fn disconnect_client(&self, client_id: ClientActorId) -> Result<(), ReducerCallError> {
        match *self {}
    }
    pub async fn init_database(
        &self,
        program: Program,
        environment: BTreeMap<String, String>,
    ) -> anyhow::Result<InitDatabaseResult> {
        match *self {}
    }
    pub async fn call_view(&self, cmd: ViewCommand) -> ViewCommandResult {
        match *self {}
    }
    pub(in crate::host) async fn enqueue_call_view(
        &self,
        cmd: ViewCommand,
        metric: ViewCommandMetric,
        on_panic: JsFatalHook,
    ) {
        match *self {}
    }
    pub(in crate::host) async fn call_sql(&self, cmd: SqlCommand) -> SqlCommandResult {
        match *self {}
    }
    pub(in crate::host) async fn enqueue_one_off_query(&self, request: OneOffQueryRequest, on_panic: JsFatalHook) {
        match *self {}
    }
}

pub enum JsProcedureInstance {}
impl JsProcedureInstance {
    pub(in crate::host) fn is_closed(&self) -> bool {
        match *self {}
    }
    pub async fn call_procedure(&self, params: CallProcedureParams) -> CallProcedureReturn {
        match *self {}
    }
    pub async fn call_http_handler(
        &self,
        params: CallHttpHandlerParams,
    ) -> Result<(spacetimedb_lib::http::Response, bytes::Bytes), HttpHandlerCallError> {
        match *self {}
    }
    pub(in crate::host) async fn enqueue_procedure(&self, params: CallProcedureParams) -> JsProcedureCall {
        match *self {}
    }
    pub(in crate::host) async fn call_scheduled_procedure(
        &self,
        params: ScheduledFunctionParams,
    ) -> CallScheduledFunctionResult {
        match *self {}
    }
}

pub(in crate::host) type JsFatalHook = Arc<dyn Fn() + Send + Sync + 'static>;
pub(in crate::host) enum JsProcedureCall {}
pub(in crate::host) enum JsProcedureCallCompletion {
    Completed(CallProcedureReturn),
    Panicked,
    WorkerExited,
}
impl JsProcedureCall {
    pub(in crate::host) async fn receive(self) -> JsProcedureCallCompletion {
        match self {}
    }
}

pub(in crate::host) struct V8HeapMetrics;
impl V8HeapMetrics {
    pub(in crate::host) fn remove_all_metric_label_values_for_database(database_identity: &Identity) {}
}
